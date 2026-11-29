//! Lot Rewards: the owner's switch (Back Office), the runner's status feed (internal token) and a tokenless public
//! status for the marketing site. No qualifying rule lives here - those are frozen per cycle in the runner.
//!
//! States: `running` (cycles roll over by themselves), `closing` (the current cycle finishes and pays, no new one
//! starts), `closed_now` (counting froze at `closedNowAt`; reached tiers are paid at the next payout run), `closed`
//! (nothing runs; back to `running` starts a fresh cycle). The Back Office may move running → closing,
//! closing → running, running → closed_now (only when the cycle's published rules allow an early close) and
//! closed → running. The runner moves closing → closed and closed_now → closed once the final payout is done.

use axum::extract::State;
use axum::Json;
use chrono::{DateTime, Utc};
use serde::Deserialize;
use serde_json::{json, Value};
use sqlx::Row;

use super::{ROLES_READ, ROLES_WRITE, StaffCtx, Tenant};
use crate::audit::{self, Actor};
use crate::error::{ApiResult, invalid};
use crate::state::AppState;

pub const STATES: &[&str] = &["running", "closing", "closed_now", "closed"];

/// Whether the Back Office may move the switch from `from` to `to`; the runner's own moves are listed apart.
pub fn owner_transition_allowed(from: &str, to: &str) -> bool {
    matches!((from, to), ("running", "closing") | ("closing", "running") | ("running", "closed_now") | ("closed", "running"))
}

pub fn runner_transition_allowed(from: &str, to: &str) -> bool {
    matches!((from, to), ("closing", "closed") | ("closed_now", "closed"))
}

fn row_json(r: &sqlx::postgres::PgRow) -> Value {
    json!({
        "state": r.get::<String, _>("state"),
        "changedAt": r.get::<DateTime<Utc>, _>("changed_at"),
        "changedBy": r.get::<String, _>("changed_by"),
        "closedNowAt": r.get::<Option<DateTime<Utc>>, _>("closed_now_at"),
        "cycle": r.get::<sqlx::types::Json<Value>, _>("cycle").0,
        "status": r.get::<sqlx::types::Json<Value>, _>("status").0,
        "updatedAt": r.get::<DateTime<Utc>, _>("updated_at"),
    })
}

async fn load(st: &AppState, tenant: &str) -> ApiResult<Value> {
    sqlx::query("INSERT INTO lot_rewards (tenant) VALUES ($1) ON CONFLICT (tenant) DO NOTHING").bind(tenant).execute(&st.pool).await?;
    let r = sqlx::query("SELECT * FROM lot_rewards WHERE tenant = $1").bind(tenant).fetch_one(&st.pool).await?;
    Ok(row_json(&r))
}

async fn history(st: &AppState, tenant: &str) -> ApiResult<Vec<Value>> {
    let rows = sqlx::query("SELECT * FROM lot_reward_cycles WHERE tenant = $1 ORDER BY n DESC LIMIT 50").bind(tenant).fetch_all(&st.pool).await?;
    Ok(rows
        .iter()
        .map(|r| {
            json!({
                "n": r.get::<i32, _>("n"),
                "startsAt": r.get::<DateTime<Utc>, _>("starts_at"),
                "endsAt": r.get::<DateTime<Utc>, _>("ends_at"),
                "rulesVersion": r.get::<String, _>("rules_version"),
                "enrolled": r.get::<i32, _>("enrolled"),
                "completers": r.get::<i32, _>("completers"),
                "paidUsd": crate::money::num(r.get("paid_usd")),
                "revenueFeeUsd": r.get::<Option<rust_decimal::Decimal>, _>("revenue_fee_usd").map(crate::money::num),
                "realisedCover": r.get::<Option<rust_decimal::Decimal>, _>("realised_cover").map(crate::money::num),
                "closedAt": r.get::<DateTime<Utc>, _>("closed_at"),
                "note": r.get::<Option<String>, _>("note"),
            })
        })
        .collect())
}

/// `GET /v1/growth/admin/lot-rewards` (read): the switch, the live status and the cycle history.
pub async fn get(State(st): State<AppState>, s: StaffCtx) -> ApiResult<Json<Value>> {
    s.require(ROLES_READ)?;
    let mut v = load(&st, &s.tenant).await?;
    v["history"] = json!(history(&st, &s.tenant).await?);
    Ok(Json(v))
}

#[derive(Deserialize)]
pub struct StateBody {
    state: String,
    #[serde(default)]
    reason: Option<String>,
}

/// `PUT /v1/growth/admin/lot-rewards/state` (write): one of the owner's four moves, audited with the staff member
/// and their reason. `closed_now` records the instant counting froze and is refused when the running cycle's
/// published rules carry no early-termination clause (`cycle.allowEarlyClose`).
pub async fn put_state(State(st): State<AppState>, s: StaffCtx, Json(b): Json<StateBody>) -> ApiResult<Json<Value>> {
    s.require(ROLES_WRITE)?;
    let to = b.state.trim().to_lowercase();
    if !STATES.contains(&to.as_str()) {
        return Err(invalid("state", "running, closing, closed_now or closed."));
    }
    let before = load(&st, &s.tenant).await?;
    let from = before["state"].as_str().unwrap_or("running").to_string();
    if from == to {
        return Ok(Json(before));
    }
    if !owner_transition_allowed(&from, &to) {
        return Err(invalid("state", &format!("Cannot move from {from} to {to}.")));
    }
    if to == "closed_now" && !before["cycle"]["allowEarlyClose"].as_bool().unwrap_or(false) {
        return Err(invalid("state", "The published rules of this cycle have no early-termination clause; closing now is not available. Use \"Close at end of cycle\"."));
    }
    let now = Utc::now();
    let mut tx = st.pool.begin().await?;
    sqlx::query("UPDATE lot_rewards SET state = $2, changed_at = $3, changed_by = $4, closed_now_at = CASE WHEN $2 = 'closed_now' THEN $3 ELSE closed_now_at END, updated_at = $3 WHERE tenant = $1")
        .bind(&s.tenant)
        .bind(&to)
        .bind(now)
        .bind(s.actor().label())
        .execute(&mut *tx)
        .await?;
    let after = json!({"state": to, "changedAt": now, "closedNowAt": if to == "closed_now" { Some(now) } else { before["closedNowAt"].as_str().and_then(|x| x.parse::<DateTime<Utc>>().ok()) }});
    audit::record(&mut *tx, &s.tenant, &s.actor(), "lot_rewards.state", Some(format!("lot_rewards:{}", s.tenant)), Some(json!({"state": from})), Some(after), b.reason.as_deref()).await?;
    tx.commit().await?;
    let mut v = load(&st, &s.tenant).await?;
    v["history"] = json!(history(&st, &s.tenant).await?);
    Ok(Json(v))
}

#[derive(Deserialize)]
pub struct StatusBody {
    #[serde(default)]
    cycle: Option<Value>,
    #[serde(default)]
    status: Option<Value>,
    /// the runner's own moves: closing -> closed, closed_now -> closed
    #[serde(default)]
    state: Option<String>,
}

/// `PUT /v1/growth/admin/lot-rewards/status` (internal token, no staff): the runner refreshes the cycle block and
/// the live numbers after every run, and reports the end of a cycle.
pub async fn put_status(State(st): State<AppState>, Tenant(tenant): Tenant, Json(b): Json<StatusBody>) -> ApiResult<Json<Value>> {
    let before = load(&st, &tenant).await?;
    let mut tx = st.pool.begin().await?;
    if let Some(c) = &b.cycle {
        if !c.is_object() {
            return Err(invalid("cycle", "An object."));
        }
        sqlx::query("UPDATE lot_rewards SET cycle = $2, updated_at = now() WHERE tenant = $1").bind(&tenant).bind(sqlx::types::Json(c)).execute(&mut *tx).await?;
    }
    if let Some(sv) = &b.status {
        if !sv.is_object() {
            return Err(invalid("status", "An object."));
        }
        let mut sv = sv.clone();
        sv["updatedAt"] = json!(Utc::now());
        sqlx::query("UPDATE lot_rewards SET status = $2, updated_at = now() WHERE tenant = $1").bind(&tenant).bind(sqlx::types::Json(&sv)).execute(&mut *tx).await?;
    }
    if let Some(to) = b.state.as_deref().map(|x| x.trim().to_lowercase()) {
        let from = before["state"].as_str().unwrap_or("running");
        if from != to {
            if !runner_transition_allowed(from, &to) {
                return Err(invalid("state", &format!("The runner cannot move from {from} to {to}.")));
            }
            sqlx::query("UPDATE lot_rewards SET state = $2, changed_at = now(), changed_by = 'system', updated_at = now() WHERE tenant = $1").bind(&tenant).bind(&to).execute(&mut *tx).await?;
            audit::record(&mut *tx, &tenant, &Actor::system(), "lot_rewards.state", Some(format!("lot_rewards:{tenant}")), Some(json!({"state": from})), Some(json!({"state": to})), Some("runner: final payout done")).await?;
        }
    }
    tx.commit().await?;
    Ok(Json(load(&st, &tenant).await?))
}

#[derive(Deserialize)]
pub struct CycleBody {
    n: i32,
    #[serde(rename = "startsAt")]
    starts_at: DateTime<Utc>,
    #[serde(rename = "endsAt")]
    ends_at: DateTime<Utc>,
    #[serde(rename = "rulesVersion")]
    rules_version: String,
    #[serde(default)]
    enrolled: i32,
    #[serde(default)]
    completers: i32,
    #[serde(default, rename = "paidUsd")]
    paid_usd: f64,
    #[serde(default, rename = "revenueFeeUsd")]
    revenue_fee_usd: Option<f64>,
    #[serde(default, rename = "realisedCover")]
    realised_cover: Option<f64>,
    #[serde(default)]
    note: Option<String>,
}

/// `POST /v1/growth/admin/lot-rewards/cycles` (internal token): the runner records a closed cycle (idempotent per n).
pub async fn post_cycle(State(st): State<AppState>, Tenant(tenant): Tenant, Json(b): Json<CycleBody>) -> ApiResult<Json<Value>> {
    let dec = |v: f64| rust_decimal::Decimal::from_f64_retain(v).unwrap_or_default();
    sqlx::query(
        "INSERT INTO lot_reward_cycles (tenant, n, starts_at, ends_at, rules_version, enrolled, completers, paid_usd, revenue_fee_usd, realised_cover, note)
         VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)
         ON CONFLICT (tenant, n) DO UPDATE SET enrolled = EXCLUDED.enrolled, completers = EXCLUDED.completers, paid_usd = EXCLUDED.paid_usd, revenue_fee_usd = EXCLUDED.revenue_fee_usd, realised_cover = EXCLUDED.realised_cover, note = EXCLUDED.note, closed_at = now()",
    )
    .bind(&tenant)
    .bind(b.n)
    .bind(b.starts_at)
    .bind(b.ends_at)
    .bind(&b.rules_version)
    .bind(b.enrolled)
    .bind(b.completers)
    .bind(dec(b.paid_usd))
    .bind(b.revenue_fee_usd.map(dec))
    .bind(b.realised_cover.map(dec))
    .bind(&b.note)
    .execute(&st.pool)
    .await?;
    Ok(Json(json!({"history": history(&st, &tenant).await?})))
}

/// `GET /public/lot-rewards` (no token): what the marketing site shows - the state, the cycle dates and the
/// headline counts. No client data.
pub async fn public_status(State(st): State<AppState>) -> ApiResult<Json<Value>> {
    let v = load(&st, "ezymex").await?;
    Ok(Json(json!({
        "state": v["state"],
        "closedNowAt": v["closedNowAt"],
        "cycle": v["cycle"],
        "enrolled": v["status"]["enrolled"],
        "day": v["status"]["day"],
        "updatedAt": v["status"]["updatedAt"],
    })))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn owner_moves() {
        assert!(owner_transition_allowed("running", "closing"));
        assert!(owner_transition_allowed("closing", "running"));
        assert!(owner_transition_allowed("running", "closed_now"));
        assert!(owner_transition_allowed("closed", "running"));
        assert!(!owner_transition_allowed("closing", "closed"));
        assert!(!owner_transition_allowed("closed_now", "running"));
        assert!(!owner_transition_allowed("running", "closed"));
        assert!(!owner_transition_allowed("closed", "closing"));
    }

    #[test]
    fn runner_moves() {
        assert!(runner_transition_allowed("closing", "closed"));
        assert!(runner_transition_allowed("closed_now", "closed"));
        assert!(!runner_transition_allowed("running", "closed"));
        assert!(!runner_transition_allowed("closed", "running"));
    }
}
