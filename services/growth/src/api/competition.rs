//! Trading Competition: the owner's switch and prize table (Back Office), the runner's status / rules / windows /
//! winners feed (internal token) and a tokenless public status for the marketing site (window, prize names,
//! anonymised leaderboard, the published rules text). The ranking rules live in the runner
//! (services/growth/scripts/competition); nothing here decides an award.
//!
//! States and moves are the Lot Rewards ones: `running` (windows roll by themselves), `closing`, `closed_now`
//! (only when the window's published rules carry the early-termination clause), `closed`. The runner moves
//! closing → closed and closed_now → closed after the final award run.

use axum::extract::{Path, State};
use axum::response::Response;
use axum::Json;
use chrono::{DateTime, Utc};
use serde::Deserialize;
use serde_json::{json, Value};
use sqlx::Row;

use super::lot_rewards::{owner_transition_allowed, runner_transition_allowed, STATES};
use super::{ROLES_READ, ROLES_WRITE, StaffCtx, Tenant};
use crate::audit::{self, Actor};
use crate::error::{ApiResult, invalid};
use crate::state::AppState;

pub const DEPOSIT_TIERS: &[i64] = &[100, 300, 1000];
pub const ICONS: &[&str] = &["bike", "ship", "car", "laptop", "gamepad", "plane", "beach", "gift"];
/// The published grounds for disqualification (the rules text lists exactly these).
pub const FAIR_PLAY_GROUNDS: &[&str] = &[
    "latency arbitrage",
    "trading on a third party's account",
    "more than one client profile",
    "collusion between accounts to generate volume",
    "an unresolved identity check",
    "breach of the Client Agreement",
];

pub const ELIGIBILITY_LINE: &str = "Self-directed retail accounts only. IB-referred and managed accounts are not eligible.";
pub const TERMS_LINE: &str = "Terms & Conditions apply. Only the first-time deposit counts for the competition.";

/// "1st", "2nd–10th".
pub fn position_label(from: i64, to: i64) -> String {
    fn ord(n: i64) -> String {
        let s = match (n % 10, n % 100) {
            (1, 11) | (2, 12) | (3, 13) => "th",
            (1, _) => "st",
            (2, _) => "nd",
            (3, _) => "rd",
            _ => "th",
        };
        format!("{n}{s}")
    }
    if from == to { ord(from) } else { format!("{}–{}", ord(from), ord(to)) }
}

fn dec(v: f64) -> rust_decimal::Decimal {
    rust_decimal::Decimal::from_f64_retain(v).unwrap_or_default()
}

fn row_json(r: &sqlx::postgres::PgRow) -> Value {
    json!({
        "state": r.get::<String, _>("state"),
        "changedAt": r.get::<DateTime<Utc>, _>("changed_at"),
        "changedBy": r.get::<String, _>("changed_by"),
        "closedNowAt": r.get::<Option<DateTime<Utc>>, _>("closed_now_at"),
        "window": r.get::<sqlx::types::Json<Value>, _>("wnd").0,
        "status": r.get::<sqlx::types::Json<Value>, _>("status").0,
        "pauseClearedAt": r.get::<Option<DateTime<Utc>>, _>("pause_cleared_at"),
        "pauseClearedBy": r.get::<Option<String>, _>("pause_cleared_by"),
        "updatedAt": r.get::<DateTime<Utc>, _>("updated_at"),
    })
}

async fn load(st: &AppState, tenant: &str) -> ApiResult<Value> {
    sqlx::query("INSERT INTO competitions (tenant) VALUES ($1) ON CONFLICT (tenant) DO NOTHING").bind(tenant).execute(&st.pool).await?;
    let r = sqlx::query("SELECT tenant, state, changed_at, changed_by, closed_now_at, wnd, status, pause_cleared_at, pause_cleared_by, updated_at FROM competitions WHERE tenant = $1").bind(tenant).fetch_one(&st.pool).await?;
    Ok(row_json(&r))
}

async fn rules(st: &AppState, tenant: &str, n: i64) -> ApiResult<Option<Value>> {
    let r = sqlx::query("SELECT n, rules_md, rules_version, config_hash, terms_version, published_at FROM competition_rules WHERE tenant = $1 AND n = $2").bind(tenant).bind(n as i32).fetch_optional(&st.pool).await?;
    Ok(r.map(|r| {
        json!({
            "n": r.get::<i32, _>("n"),
            "md": r.get::<String, _>("rules_md"),
            "rulesVersion": r.get::<String, _>("rules_version"),
            "configHash": r.get::<String, _>("config_hash"),
            "termsVersion": r.get::<String, _>("terms_version"),
            "publishedAt": r.get::<DateTime<Utc>, _>("published_at"),
        })
    }))
}

/// The window a prize set applies to: the greatest `window_from` that is at or below `n` (a pending set, written
/// for `n + 1`, is invisible to the live window and to the public).
async fn live_window_from(st: &AppState, tenant: &str, n: i64) -> ApiResult<i32> {
    let v: Option<i32> = sqlx::query_scalar("SELECT max(window_from) FROM competition_prizes WHERE tenant = $1 AND window_from <= $2").bind(tenant).bind(n as i32).fetch_one(&st.pool).await?;
    Ok(v.unwrap_or(1))
}

async fn prizes_of(st: &AppState, tenant: &str, window_from: i32) -> ApiResult<Vec<Value>> {
    let rows = sqlx::query("SELECT id, window_from, deposit_tier, position_from, position_to, name, prize_cost_usd, cost_source, image, media_id, icon, active, sort FROM competition_prizes WHERE tenant = $1 AND window_from = $2 ORDER BY deposit_tier, sort, position_from").bind(tenant).bind(window_from).fetch_all(&st.pool).await?;
    Ok(rows
        .iter()
        .map(|r| {
            json!({
                "id": r.get::<i64, _>("id"),
                "windowFrom": r.get::<i32, _>("window_from"),
                "depositTier": r.get::<i32, _>("deposit_tier"),
                "positionFrom": r.get::<i32, _>("position_from"),
                "positionTo": r.get::<i32, _>("position_to"),
                "name": r.get::<String, _>("name"),
                "prizeCostUsd": r.get::<Option<rust_decimal::Decimal>, _>("prize_cost_usd").map(crate::money::num),
                "costSource": r.get::<String, _>("cost_source"),
                "image": r.get::<Option<String>, _>("image"),
                "mediaId": r.get::<Option<String>, _>("media_id"),
                "icon": r.get::<Option<String>, _>("icon"),
                "active": r.get::<bool, _>("active"),
                "sort": r.get::<i32, _>("sort"),
            })
        })
        .collect())
}

/// The prize set of the live window (what the public sees and the runner awards).
async fn prizes(st: &AppState, tenant: &str) -> ApiResult<Vec<Value>> {
    let n = live_n(st, tenant).await?;
    let w = live_window_from(st, tenant, n).await?;
    prizes_of(st, tenant, w).await
}

async fn live_n(st: &AppState, tenant: &str) -> ApiResult<i64> {
    let v = load(st, tenant).await?;
    Ok(v["window"]["n"].as_i64().unwrap_or(1))
}

/// The next window's settings, as the owner left them (empty = keep the live values).
async fn settings(st: &AppState, tenant: &str) -> ApiResult<Value> {
    sqlx::query("INSERT INTO competition_settings (tenant) VALUES ($1) ON CONFLICT (tenant) DO NOTHING").bind(tenant).execute(&st.pool).await?;
    let r = sqlx::query("SELECT next, updated_at, updated_by FROM competition_settings WHERE tenant = $1").bind(tenant).fetch_one(&st.pool).await?;
    Ok(json!({
        "next": r.get::<sqlx::types::Json<Value>, _>("next").0,
        "updatedAt": r.get::<DateTime<Utc>, _>("updated_at"),
        "updatedBy": r.get::<String, _>("updated_by"),
    }))
}

/// The entrants of a window: the runner's rows plus the owner's disqualifications and notes. Back Office only -
/// the public payload never carries an id.
async fn entrants(st: &AppState, tenant: &str, n: i64) -> ApiResult<Vec<Value>> {
    let rows = sqlx::query(
        "SELECT n, user_id, pseudonym, deposit_tier, entered_at, first_deposit_usd, qualifying_lots, raw_lots, qualifying_trades, rank, state, fee_revenue_usd, disqualified, dq_reason, dq_by, dq_at, note
         FROM competition_entrants WHERE tenant = $1 AND n = $2 ORDER BY deposit_tier, rank NULLS LAST, user_id",
    )
    .bind(tenant)
    .bind(n as i32)
    .fetch_all(&st.pool)
    .await?;
    Ok(rows
        .iter()
        .map(|r| {
            json!({
                "n": r.get::<i32, _>("n"),
                "userId": r.get::<i64, _>("user_id"),
                "pseudonym": r.get::<String, _>("pseudonym"),
                "depositTier": r.get::<i32, _>("deposit_tier"),
                "enteredAt": r.get::<Option<DateTime<Utc>>, _>("entered_at"),
                "firstDepositUsd": crate::money::num(r.get("first_deposit_usd")),
                "qualifyingLots": crate::money::num(r.get("qualifying_lots")),
                "rawLots": crate::money::num(r.get("raw_lots")),
                "qualifyingTrades": r.get::<i32, _>("qualifying_trades"),
                "rank": r.get::<Option<i32>, _>("rank"),
                "state": r.get::<String, _>("state"),
                "feeRevenueUsd": crate::money::num(r.get("fee_revenue_usd")),
                "disqualified": r.get::<bool, _>("disqualified"),
                "dqReason": r.get::<Option<String>, _>("dq_reason"),
                "dqBy": r.get::<Option<String>, _>("dq_by"),
                "dqAt": r.get::<Option<DateTime<Utc>>, _>("dq_at"),
                "note": r.get::<Option<String>, _>("note"),
            })
        })
        .collect())
}

async fn history(st: &AppState, tenant: &str) -> ApiResult<Vec<Value>> {
    let rows = sqlx::query("SELECT n, starts_at, ends_at, rules_version, entrants, qualified, paid_cash_usd, revenue_fee_usd, prize_cost_usd, closed_at, note FROM competition_windows WHERE tenant = $1 ORDER BY n DESC LIMIT 50").bind(tenant).fetch_all(&st.pool).await?;
    Ok(rows
        .iter()
        .map(|r| {
            json!({
                "n": r.get::<i32, _>("n"),
                "startsAt": r.get::<DateTime<Utc>, _>("starts_at"),
                "endsAt": r.get::<DateTime<Utc>, _>("ends_at"),
                "rulesVersion": r.get::<String, _>("rules_version"),
                "entrants": r.get::<i32, _>("entrants"),
                "qualified": r.get::<i32, _>("qualified"),
                "paidCashUsd": crate::money::num(r.get("paid_cash_usd")),
                "revenueFeeUsd": r.get::<Option<rust_decimal::Decimal>, _>("revenue_fee_usd").map(crate::money::num),
                "prizeCostUsd": r.get::<Option<rust_decimal::Decimal>, _>("prize_cost_usd").map(crate::money::num),
                "cover": cover_of(r.get("revenue_fee_usd"), r.get("prize_cost_usd")),
                "closedAt": r.get::<DateTime<Utc>, _>("closed_at"),
                "note": r.get::<Option<String>, _>("note"),
            })
        })
        .collect())
}

async fn winners(st: &AppState, tenant: &str) -> ApiResult<Vec<Value>> {
    let rows = sqlx::query("SELECT n, deposit_tier, position, user_id, pseudonym, lots, prize_name, award_kind, cash_usd, dispatch_status, tracking, wallet_txn, replayed, dispatched_at, dispatched_by, note FROM competition_entries WHERE tenant = $1 ORDER BY n DESC, deposit_tier, position LIMIT 200").bind(tenant).fetch_all(&st.pool).await?;
    Ok(rows
        .iter()
        .map(|r| {
            json!({
                "n": r.get::<i32, _>("n"),
                "depositTier": r.get::<i32, _>("deposit_tier"),
                "position": r.get::<i32, _>("position"),
                "userId": r.get::<i64, _>("user_id"),
                "pseudonym": r.get::<String, _>("pseudonym"),
                "lots": crate::money::num(r.get("lots")),
                "prizeName": r.get::<String, _>("prize_name"),
                "awardKind": r.get::<String, _>("award_kind"),
                "cashUsd": crate::money::num(r.get("cash_usd")),
                "dispatchStatus": r.get::<String, _>("dispatch_status"),
                "tracking": r.get::<Option<String>, _>("tracking"),
                "walletTxn": r.get::<Option<String>, _>("wallet_txn"),
                "replayed": r.get::<bool, _>("replayed"),
                "dispatchedAt": r.get::<Option<DateTime<Utc>>, _>("dispatched_at"),
                "dispatchedBy": r.get::<Option<String>, _>("dispatched_by"),
                "note": r.get::<Option<String>, _>("note"),
            })
        })
        .collect())
}

/// Fee revenue ÷ prize cost, as the card's history column shows it.
fn cover_of(fee: Option<rust_decimal::Decimal>, cost: Option<rust_decimal::Decimal>) -> Value {
    match (fee, cost) {
        (Some(f), Some(c)) if c > rust_decimal::Decimal::ZERO => crate::money::num((f / c).round_dp(2)),
        _ => Value::Null,
    }
}

async fn full(st: &AppState, tenant: &str) -> ApiResult<Value> {
    let mut v = load(st, tenant).await?;
    let n = v["window"]["n"].as_i64().unwrap_or(1);
    let live_set = live_window_from(st, tenant, n).await?;
    v["prizes"] = json!(prizes_of(st, tenant, live_set).await?);
    v["prizesNext"] = json!(prizes_of(st, tenant, (n + 1) as i32).await?);
    v["settings"] = settings(st, tenant).await?;
    v["entrants"] = json!(entrants(st, tenant, n).await?);
    v["winners"] = json!(winners(st, tenant).await?);
    v["history"] = json!(history(st, tenant).await?);
    v["rulesPreview"] = json!({
        "live": rules(st, tenant, n).await?,
        "next": rules(st, tenant, n + 1).await?,
    });
    if let Some(sv) = v["status"].as_object_mut() {
        sv.insert("fairPlayGrounds".into(), json!(FAIR_PLAY_GROUNDS));
    }
    Ok(v)
}

/// `GET /v1/growth/admin/competition` (read): switch, live status, prize table, winners, window history.
pub async fn get(State(st): State<AppState>, s: StaffCtx) -> ApiResult<Json<Value>> {
    s.require(ROLES_READ)?;
    Ok(Json(full(&st, &s.tenant).await?))
}

#[derive(Deserialize)]
pub struct StateBody {
    state: String,
    #[serde(default)]
    reason: Option<String>,
}

/// `PUT /v1/growth/admin/competition/state` (write): one of the owner's four moves, audited with the reason.
pub async fn put_state(State(st): State<AppState>, s: StaffCtx, Json(b): Json<StateBody>) -> ApiResult<Json<Value>> {
    s.require(ROLES_WRITE)?;
    let to = b.state.trim().to_lowercase();
    if !STATES.contains(&to.as_str()) {
        return Err(invalid("state", "running, closing, closed_now or closed."));
    }
    let before = load(&st, &s.tenant).await?;
    let from = before["state"].as_str().unwrap_or("running").to_string();
    if from == to {
        return Ok(Json(full(&st, &s.tenant).await?));
    }
    if !owner_transition_allowed(&from, &to) {
        return Err(invalid("state", &format!("Cannot move from {from} to {to}.")));
    }
    if to == "closed_now" && !before["window"]["allowEarlyClose"].as_bool().unwrap_or(false) {
        return Err(invalid("state", "The published rules of this window have no early-termination clause; closing now is not available. Use \"Close at end of window\"."));
    }
    let now = Utc::now();
    let mut tx = st.pool.begin().await?;
    sqlx::query("UPDATE competitions SET state = $2, changed_at = $3, changed_by = $4, closed_now_at = CASE WHEN $2 = 'closed_now' THEN $3 ELSE closed_now_at END, updated_at = $3 WHERE tenant = $1")
        .bind(&s.tenant)
        .bind(&to)
        .bind(now)
        .bind(s.actor().label())
        .execute(&mut *tx)
        .await?;
    audit::record(&mut *tx, &s.tenant, &s.actor(), "competition.state", Some(format!("competition:{}", s.tenant)), Some(json!({"state": from})), Some(json!({"state": to, "changedAt": now})), b.reason.as_deref()).await?;
    tx.commit().await?;
    Ok(Json(full(&st, &s.tenant).await?))
}

#[derive(Deserialize)]
pub struct PrizeIn {
    #[serde(rename = "depositTier")]
    deposit_tier: i64,
    #[serde(rename = "positionFrom")]
    position_from: i64,
    #[serde(rename = "positionTo")]
    position_to: i64,
    name: String,
    #[serde(default, rename = "prizeCostUsd")]
    prize_cost_usd: Option<f64>,
    /// "owner" (the owner priced it) or "estimate" (the seeded figure); a new cost defaults to "owner"
    #[serde(default, rename = "costSource")]
    cost_source: Option<String>,
    #[serde(default)]
    image: Option<String>,
    #[serde(default, rename = "mediaId")]
    media_id: Option<String>,
    #[serde(default)]
    icon: Option<String>,
    #[serde(default = "yes")]
    active: bool,
    #[serde(default)]
    sort: i32,
}

fn yes() -> bool {
    true
}

#[derive(Deserialize)]
pub struct PrizesBody {
    prizes: Vec<PrizeIn>,
    /// "live" (the open window: cosmetic fields only) or "next" (the pending set, from window n+1)
    #[serde(default)]
    scope: Option<String>,
    #[serde(default)]
    reason: Option<String>,
}

/// `PUT /v1/growth/admin/competition/prizes` (write). `scope: "live"` may change only what is cosmetic on the open
/// window (name, image, icon, cost, cost source, active, sort): its published prize set - which positions exist and
/// what each pays - never changes. `scope: "next"` replaces the pending set, which takes effect when the window
/// rolls. Audited with the whole before / after set.
pub async fn put_prizes(State(st): State<AppState>, s: StaffCtx, Json(b): Json<PrizesBody>) -> ApiResult<Json<Value>> {
    s.require(ROLES_WRITE)?;
    if b.prizes.is_empty() || b.prizes.len() > 60 {
        return Err(invalid("prizes", "1 to 60 rows."));
    }
    let scope = b.scope.as_deref().unwrap_or("live").trim().to_lowercase();
    if !matches!(scope.as_str(), "live" | "next") {
        return Err(invalid("scope", "live or next."));
    }
    let n = live_n(&st, &s.tenant).await?;
    let live_set = live_window_from(&st, &s.tenant, n).await?;
    let target: i32 = if scope == "live" { live_set } else { (n + 1) as i32 };
    let tiers: Vec<i64> = {
        let v = load(&st, &s.tenant).await?;
        v["window"]["depositTiers"].as_array().map(|a| a.iter().filter_map(|x| x.as_i64()).collect()).unwrap_or_else(|| DEPOSIT_TIERS.to_vec())
    };
    let mut seen = std::collections::HashSet::new();
    for p in &b.prizes {
        if !tiers.contains(&p.deposit_tier) && !DEPOSIT_TIERS.contains(&p.deposit_tier) {
            return Err(invalid("depositTier", "One of the window's deposit tiers."));
        }
        if p.position_from < 1 || p.position_to < p.position_from || p.position_to > 100 {
            return Err(invalid("position", "positionFrom >= 1 and positionTo >= positionFrom (at most 100)."));
        }
        let name = p.name.trim();
        if name.is_empty() || name.len() > 120 {
            return Err(invalid("name", "1 to 120 characters."));
        }
        if let Some(c) = p.prize_cost_usd {
            if !(0.0..=1_000_000.0).contains(&c) {
                return Err(invalid("prizeCostUsd", "0 to 1,000,000, or empty for \"cash alternative only\"."));
            }
        }
        if let Some(cs) = p.cost_source.as_deref() {
            if !matches!(cs, "estimate" | "owner") {
                return Err(invalid("costSource", "estimate or owner."));
            }
        }
        if let Some(i) = p.image.as_deref().map(str::trim).filter(|x| !x.is_empty()) {
            if !i.starts_with("/images/competition/") || i.len() > 200 || i.contains("..") {
                return Err(invalid("image", "A path under /images/competition/ (self-hosted), or empty."));
            }
        }
        if let Some(m) = p.media_id.as_deref().map(str::trim).filter(|x| !x.is_empty()) {
            if !crate::media::valid_id(m) || !crate::media::exists(&st, &s.tenant, m).await? {
                return Err(invalid("mediaId", "An image uploaded through this Back Office."));
            }
        }
        if let Some(i) = p.icon.as_deref().map(str::trim).filter(|x| !x.is_empty()) {
            if !ICONS.contains(&i) {
                return Err(invalid("icon", "bike, ship, car, laptop, gamepad, plane, beach or gift."));
            }
        }
        if !seen.insert((p.deposit_tier, p.position_from)) {
            return Err(invalid("positionFrom", "One row per (tier, first position)."));
        }
    }
    let before = prizes_of(&st, &s.tenant, target).await?;
    if scope == "live" {
        // the published set of the open window: the same positions, the same spans, nothing added or removed
        let mut want: Vec<(i64, i64, i64)> = b.prizes.iter().map(|p| (p.deposit_tier, p.position_from, p.position_to)).collect();
        let mut have: Vec<(i64, i64, i64)> = before.iter().map(|p| (p["depositTier"].as_i64().unwrap_or(0), p["positionFrom"].as_i64().unwrap_or(0), p["positionTo"].as_i64().unwrap_or(0))).collect();
        want.sort();
        have.sort();
        if want != have {
            return Err(invalid("prizes", "The open window's published prize set cannot change. Save it as the next window's set."));
        }
    }
    let mut tx = st.pool.begin().await?;
    sqlx::query("DELETE FROM competition_prizes WHERE tenant = $1 AND window_from = $2").bind(&s.tenant).bind(target).execute(&mut *tx).await?;
    for (i, p) in b.prizes.iter().enumerate() {
        let prior = before.iter().find(|x| x["depositTier"].as_i64() == Some(p.deposit_tier) && x["positionFrom"].as_i64() == Some(p.position_from));
        let prior_cost = prior.and_then(|x| x["prizeCostUsd"].as_f64());
        let prior_source = prior.and_then(|x| x["costSource"].as_str()).unwrap_or("estimate");
        // a cost the owner typed is the owner's; an untouched seeded figure keeps its label
        let source = match p.cost_source.as_deref() {
            Some(cs) => cs.to_string(),
            None if p.prize_cost_usd != prior_cost => "owner".into(),
            None => prior_source.to_string(),
        };
        sqlx::query(
            "INSERT INTO competition_prizes (tenant, window_from, deposit_tier, position_from, position_to, name, prize_cost_usd, cost_source, image, media_id, icon, active, sort, updated_by)
             VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)",
        )
        .bind(&s.tenant)
        .bind(target)
        .bind(p.deposit_tier as i32)
        .bind(p.position_from as i32)
        .bind(p.position_to as i32)
        .bind(p.name.trim())
        .bind(p.prize_cost_usd.map(dec))
        .bind(&source)
        .bind(p.image.as_deref().map(str::trim).filter(|x| !x.is_empty()))
        .bind(p.media_id.as_deref().map(str::trim).filter(|x| !x.is_empty()))
        .bind(p.icon.as_deref().map(str::trim).filter(|x| !x.is_empty()))
        .bind(p.active)
        .bind(if p.sort != 0 { p.sort } else { i as i32 })
        .bind(s.actor().label())
        .execute(&mut *tx)
        .await?;
    }
    let after = prizes_of_tx(&mut tx, &s.tenant, target).await?;
    audit::record(&mut *tx, &s.tenant, &s.actor(), "competition.prizes", Some(format!("competition:{}:prizes:{scope}:w{target}", s.tenant)), Some(json!(before)), Some(json!(after)), b.reason.as_deref()).await?;
    tx.commit().await?;
    Ok(Json(full(&st, &s.tenant).await?))
}

async fn prizes_of_tx(tx: &mut sqlx::Transaction<'_, sqlx::Postgres>, tenant: &str, window_from: i32) -> ApiResult<Vec<Value>> {
    let rows = sqlx::query("SELECT deposit_tier, position_from, position_to, name, prize_cost_usd, cost_source, active FROM competition_prizes WHERE tenant = $1 AND window_from = $2 ORDER BY deposit_tier, position_from").bind(tenant).bind(window_from).fetch_all(&mut **tx).await?;
    Ok(rows
        .iter()
        .map(|r| {
            json!({"depositTier": r.get::<i32, _>("deposit_tier"), "positionFrom": r.get::<i32, _>("position_from"), "positionTo": r.get::<i32, _>("position_to"), "name": r.get::<String, _>("name"),
                   "prizeCostUsd": r.get::<Option<rust_decimal::Decimal>, _>("prize_cost_usd").map(crate::money::num), "costSource": r.get::<String, _>("cost_source"), "active": r.get::<bool, _>("active")})
        })
        .collect())
}

#[derive(Deserialize)]
pub struct SettingsBody {
    next: Value,
    #[serde(default)]
    reason: Option<String>,
}

/// `PUT /v1/growth/admin/competition/settings` (write): the NEXT window's numbers. The open window keeps the terms
/// it published; the runner applies these when it rolls. Audited.
pub async fn put_settings(State(st): State<AppState>, s: StaffCtx, Json(b): Json<SettingsBody>) -> ApiResult<Json<Value>> {
    s.require(ROLES_WRITE)?;
    let o = match b.next.as_object() {
        Some(o) => o.clone(),
        None => return Err(invalid("next", "An object.")),
    };
    let mut clean = serde_json::Map::new();
    for (k, v) in &o {
        match k.as_str() {
            "depositTiers" => {
                let a = v.as_array().ok_or_else(|| invalid("depositTiers", "A list of amounts."))?;
                if a.is_empty() || a.len() > 6 {
                    return Err(invalid("depositTiers", "1 to 6 amounts."));
                }
                let mut t: Vec<i64> = Vec::new();
                for x in a {
                    let n = x.as_i64().filter(|n| (1..=1_000_000).contains(n)).ok_or_else(|| invalid("depositTiers", "Whole amounts from 1."))?;
                    t.push(n);
                }
                t.sort_unstable();
                t.dedup();
                clean.insert(k.clone(), json!(t));
            }
            "windowDays" => {
                let n = v.as_i64().filter(|n| (7..=120).contains(n)).ok_or_else(|| invalid("windowDays", "7 to 120 days."))?;
                clean.insert(k.clone(), json!(n));
            }
            "minQualifiedEntrants" => {
                let n = v.as_i64().filter(|n| (1..=10_000).contains(n)).ok_or_else(|| invalid("minQualifiedEntrants", "1 to 10,000."))?;
                clean.insert(k.clone(), json!(n));
            }
            "coverMultiple" => {
                let n = v.as_f64().filter(|n| (1.0..=20.0).contains(n)).ok_or_else(|| invalid("coverMultiple", "1.0 to 20.0."))?;
                clean.insert(k.clone(), json!(n));
            }
            "cashShare" | "splitShare" => {
                let field: &'static str = if k == "cashShare" { "cashShare" } else { "splitShare" };
                let n = v.as_f64().filter(|n| (0.0..=1.0).contains(n)).ok_or_else(|| invalid(field, "0 to 1 (a share of the tier's fee revenue)."))?;
                clean.insert(k.clone(), json!(n));
            }
            "positionShares" => {
                let m = v.as_object().ok_or_else(|| invalid("positionShares", "An object {\"1\": 0.6, ...}."))?;
                let mut total = 0.0;
                for (pk, pv) in m {
                    pk.parse::<i32>().ok().filter(|p| (1..=100).contains(p)).ok_or_else(|| invalid("positionShares", "Positions 1 to 100."))?;
                    let n = pv.as_f64().filter(|n| (0.0..=1.0).contains(n)).ok_or_else(|| invalid("positionShares", "Each share is 0 to 1."))?;
                    total += n;
                }
                if total > 1.0 + 1e-9 {
                    return Err(invalid("positionShares", "The shares add up to more than the whole pool."));
                }
                clean.insert(k.clone(), v.clone());
            }
            _ => return Err(invalid("next", "Unknown setting.")),
        }
    }
    let before = settings(&st, &s.tenant).await?;
    let mut tx = st.pool.begin().await?;
    sqlx::query("INSERT INTO competition_settings (tenant, next, updated_at, updated_by) VALUES ($1,$2,now(),$3) ON CONFLICT (tenant) DO UPDATE SET next = EXCLUDED.next, updated_at = now(), updated_by = EXCLUDED.updated_by")
        .bind(&s.tenant)
        .bind(sqlx::types::Json(Value::Object(clean.clone())))
        .bind(s.actor().label())
        .execute(&mut *tx)
        .await?;
    audit::record(&mut *tx, &s.tenant, &s.actor(), "competition.settings", Some(format!("competition:{}", s.tenant)), Some(before["next"].clone()), Some(json!(Value::Object(clean))), b.reason.as_deref()).await?;
    tx.commit().await?;
    Ok(Json(full(&st, &s.tenant).await?))
}

#[derive(Deserialize)]
pub struct EntrantIn {
    #[serde(rename = "userId")]
    user_id: i64,
    pseudonym: String,
    #[serde(rename = "depositTier")]
    deposit_tier: i32,
    #[serde(default, rename = "enteredAt")]
    entered_at: Option<DateTime<Utc>>,
    #[serde(default, rename = "firstDepositUsd")]
    first_deposit_usd: f64,
    #[serde(default, rename = "qualifyingLots")]
    qualifying_lots: f64,
    #[serde(default, rename = "rawLots")]
    raw_lots: f64,
    #[serde(default, rename = "qualifyingTrades")]
    qualifying_trades: i32,
    #[serde(default)]
    rank: Option<i32>,
    #[serde(default)]
    state: Option<String>,
    #[serde(default, rename = "feeRevenueUsd")]
    fee_revenue_usd: f64,
}

#[derive(Deserialize)]
pub struct EntrantsBody {
    n: i32,
    entrants: Vec<EntrantIn>,
}

/// `PUT /v1/growth/admin/competition/entrants` (internal token): the runner's rows for the open window, refreshed
/// every run. A disqualification is the owner's and is never overwritten here.
pub async fn put_entrants(State(st): State<AppState>, Tenant(tenant): Tenant, Json(b): Json<EntrantsBody>) -> ApiResult<Json<Value>> {
    if b.entrants.len() > 5_000 {
        return Err(invalid("entrants", "At most 5,000 rows."));
    }
    let mut tx = st.pool.begin().await?;
    for e in &b.entrants {
        let state = match e.state.as_deref() {
            Some("equity_paused") => "equity_paused",
            _ => "active",
        };
        sqlx::query(
            "INSERT INTO competition_entrants (tenant, n, user_id, pseudonym, deposit_tier, entered_at, first_deposit_usd, qualifying_lots, raw_lots, qualifying_trades, rank, state, fee_revenue_usd, updated_at)
             VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13, now())
             ON CONFLICT (tenant, n, user_id) DO UPDATE SET pseudonym = EXCLUDED.pseudonym, deposit_tier = EXCLUDED.deposit_tier, entered_at = COALESCE(competition_entrants.entered_at, EXCLUDED.entered_at),
               first_deposit_usd = EXCLUDED.first_deposit_usd, qualifying_lots = EXCLUDED.qualifying_lots, raw_lots = EXCLUDED.raw_lots, qualifying_trades = EXCLUDED.qualifying_trades,
               rank = EXCLUDED.rank, fee_revenue_usd = EXCLUDED.fee_revenue_usd, updated_at = now(),
               state = CASE WHEN competition_entrants.disqualified THEN 'disqualified' ELSE EXCLUDED.state END",
        )
        .bind(&tenant)
        .bind(b.n)
        .bind(e.user_id)
        .bind(&e.pseudonym)
        .bind(e.deposit_tier)
        .bind(e.entered_at)
        .bind(dec(e.first_deposit_usd))
        .bind(dec(e.qualifying_lots))
        .bind(dec(e.raw_lots))
        .bind(e.qualifying_trades)
        .bind(e.rank)
        .bind(state)
        .bind(dec(e.fee_revenue_usd))
        .execute(&mut *tx)
        .await?;
    }
    tx.commit().await?;
    Ok(Json(json!({"entrants": entrants(&st, &tenant, b.n as i64).await?})))
}

#[derive(Deserialize)]
pub struct DqBody {
    #[serde(default)]
    reason: Option<String>,
    #[serde(default)]
    note: Option<String>,
}

/// `POST /v1/growth/admin/competition/entrants/{n}/{userId}/disqualify` (write): the owner disqualifies an entrant
/// on one of the published fair-play grounds. Reversible, audited; the runner drops them from the ranking on its
/// next run. There is no way here to change a rank, a lot count or an award.
pub async fn disqualify(State(st): State<AppState>, s: StaffCtx, Path((n, user_id)): Path<(i32, i64)>, Json(b): Json<DqBody>) -> ApiResult<Json<Value>> {
    s.require(ROLES_WRITE)?;
    let reason = b.reason.as_deref().map(str::trim).unwrap_or_default().to_string();
    if !FAIR_PLAY_GROUNDS.contains(&reason.as_str()) {
        return Err(invalid("reason", "One of the published grounds for disqualification."));
    }
    let now = Utc::now();
    let mut tx = st.pool.begin().await?;
    let r = sqlx::query("UPDATE competition_entrants SET disqualified = true, state = 'disqualified', dq_reason = $4, dq_by = $5, dq_at = $6, note = COALESCE($7, note), updated_at = now() WHERE tenant = $1 AND n = $2 AND user_id = $3 RETURNING pseudonym")
        .bind(&s.tenant)
        .bind(n)
        .bind(user_id)
        .bind(&reason)
        .bind(s.actor().label())
        .bind(now)
        .bind(b.note.as_deref().map(str::trim).filter(|x| !x.is_empty()))
        .fetch_optional(&mut *tx)
        .await?;
    if r.is_none() {
        return Err(invalid("userId", "No entrant with that id in this window."));
    }
    audit::record(&mut *tx, &s.tenant, &s.actor(), "competition.disqualify", Some(format!("competition:{}:{n}:{user_id}", s.tenant)), Some(json!({"disqualified": false})), Some(json!({"disqualified": true, "reason": reason, "at": now})), b.note.as_deref()).await?;
    tx.commit().await?;
    Ok(Json(full(&st, &s.tenant).await?))
}

/// `POST .../entrants/{n}/{userId}/reinstate` (write): undoes a disqualification. Audited.
pub async fn reinstate(State(st): State<AppState>, s: StaffCtx, Path((n, user_id)): Path<(i32, i64)>, Json(b): Json<DqBody>) -> ApiResult<Json<Value>> {
    s.require(ROLES_WRITE)?;
    let mut tx = st.pool.begin().await?;
    let r = sqlx::query("UPDATE competition_entrants SET disqualified = false, state = 'active', dq_reason = NULL, dq_by = NULL, dq_at = NULL, updated_at = now() WHERE tenant = $1 AND n = $2 AND user_id = $3 RETURNING dq_reason")
        .bind(&s.tenant)
        .bind(n)
        .bind(user_id)
        .fetch_optional(&mut *tx)
        .await?;
    if r.is_none() {
        return Err(invalid("userId", "No entrant with that id in this window."));
    }
    audit::record(&mut *tx, &s.tenant, &s.actor(), "competition.reinstate", Some(format!("competition:{}:{n}:{user_id}", s.tenant)), Some(json!({"disqualified": true})), Some(json!({"disqualified": false})), b.reason.as_deref()).await?;
    tx.commit().await?;
    Ok(Json(full(&st, &s.tenant).await?))
}

#[derive(Deserialize)]
pub struct NoteBody {
    note: String,
}

/// `POST .../entrants/{n}/{userId}/note` (write): a free note on an entrant. Audited.
pub async fn entrant_note(State(st): State<AppState>, s: StaffCtx, Path((n, user_id)): Path<(i32, i64)>, Json(b): Json<NoteBody>) -> ApiResult<Json<Value>> {
    s.require(ROLES_WRITE)?;
    let note = b.note.trim();
    if note.len() > 500 {
        return Err(invalid("note", "At most 500 characters."));
    }
    let mut tx = st.pool.begin().await?;
    let r = sqlx::query("UPDATE competition_entrants SET note = $4, updated_at = now() WHERE tenant = $1 AND n = $2 AND user_id = $3 RETURNING pseudonym").bind(&s.tenant).bind(n).bind(user_id).bind(note).fetch_optional(&mut *tx).await?;
    if r.is_none() {
        return Err(invalid("userId", "No entrant with that id in this window."));
    }
    audit::record(&mut *tx, &s.tenant, &s.actor(), "competition.entrant_note", Some(format!("competition:{}:{n}:{user_id}", s.tenant)), None, Some(json!({"note": note})), None).await?;
    tx.commit().await?;
    Ok(Json(full(&st, &s.tenant).await?))
}

#[derive(Deserialize)]
pub struct FulfilmentBody {
    status: String,
    #[serde(default)]
    tracking: Option<String>,
    #[serde(default)]
    note: Option<String>,
}

/// `POST .../winners/{n}/{tier}/{position}/fulfilment` (write): the owner moves a physical prize along
/// pending → contacted → dispatched → delivered, with a tracking number and a note. Audited. Software never
/// fulfils a physical prize.
pub async fn fulfilment(State(st): State<AppState>, s: StaffCtx, Path((n, tier, position)): Path<(i32, i32, i32)>, Json(b): Json<FulfilmentBody>) -> ApiResult<Json<Value>> {
    s.require(ROLES_WRITE)?;
    let status = b.status.trim().to_lowercase();
    if !matches!(status.as_str(), "pending" | "contacted" | "dispatched" | "delivered") {
        return Err(invalid("status", "pending, contacted, dispatched or delivered."));
    }
    let now = Utc::now();
    let mut tx = st.pool.begin().await?;
    let r = sqlx::query(
        "UPDATE competition_entries SET dispatch_status = $5, tracking = COALESCE($6, tracking), note = COALESCE($7, note),
           dispatched_at = CASE WHEN $5 IN ('dispatched','delivered') THEN COALESCE(dispatched_at, $8) ELSE dispatched_at END,
           dispatched_by = CASE WHEN $5 IN ('dispatched','delivered') THEN $9 ELSE dispatched_by END
         WHERE tenant = $1 AND n = $2 AND deposit_tier = $3 AND position = $4 AND award_kind = 'prize' RETURNING dispatch_status, user_id",
    )
    .bind(&s.tenant)
    .bind(n)
    .bind(tier)
    .bind(position)
    .bind(&status)
    .bind(b.tracking.as_deref().map(str::trim).filter(|x| !x.is_empty()))
    .bind(b.note.as_deref().map(str::trim).filter(|x| !x.is_empty()))
    .bind(now)
    .bind(s.actor().label())
    .fetch_optional(&mut *tx)
    .await?;
    let Some(_) = r else {
        return Err(invalid("position", "No physical-prize winner at that window, tier and position."));
    };
    audit::record(&mut *tx, &s.tenant, &s.actor(), "competition.fulfilment", Some(format!("competition:{}:{n}:{tier}:{position}", s.tenant)), None, Some(json!({"status": status, "tracking": b.tracking, "at": now})), b.note.as_deref()).await?;
    tx.commit().await?;
    Ok(Json(full(&st, &s.tenant).await?))
}

#[derive(Deserialize)]
pub struct StatusBody {
    #[serde(default)]
    window: Option<Value>,
    #[serde(default)]
    status: Option<Value>,
    #[serde(default)]
    state: Option<String>,
}

/// `PUT /v1/growth/admin/competition/status` (internal token): the runner's report after every run, and its two
/// own moves (closing → closed, closed_now → closed).
pub async fn put_status(State(st): State<AppState>, Tenant(tenant): Tenant, Json(b): Json<StatusBody>) -> ApiResult<Json<Value>> {
    let before = load(&st, &tenant).await?;
    let mut tx = st.pool.begin().await?;
    if let Some(w) = &b.window {
        if !w.is_object() {
            return Err(invalid("window", "An object."));
        }
        sqlx::query("UPDATE competitions SET wnd = $2, updated_at = now() WHERE tenant = $1").bind(&tenant).bind(sqlx::types::Json(w)).execute(&mut *tx).await?;
    }
    if let Some(sv) = &b.status {
        if !sv.is_object() {
            return Err(invalid("status", "An object."));
        }
        let mut sv = sv.clone();
        sv["updatedAt"] = json!(Utc::now());
        sqlx::query("UPDATE competitions SET status = $2, updated_at = now() WHERE tenant = $1").bind(&tenant).bind(sqlx::types::Json(&sv)).execute(&mut *tx).await?;
    }
    if let Some(to) = b.state.as_deref().map(|x| x.trim().to_lowercase()) {
        let from = before["state"].as_str().unwrap_or("running");
        if from != to {
            if !runner_transition_allowed(from, &to) {
                return Err(invalid("state", &format!("The runner cannot move from {from} to {to}.")));
            }
            sqlx::query("UPDATE competitions SET state = $2, changed_at = now(), changed_by = 'system', updated_at = now() WHERE tenant = $1").bind(&tenant).bind(&to).execute(&mut *tx).await?;
            audit::record(&mut *tx, &tenant, &Actor::system(), "competition.state", Some(format!("competition:{tenant}")), Some(json!({"state": from})), Some(json!({"state": to})), Some("runner: final award run done")).await?;
        }
    }
    tx.commit().await?;
    Ok(Json(load(&st, &tenant).await?))
}

#[derive(Deserialize)]
pub struct RulesBody {
    n: i32,
    #[serde(rename = "rulesMd")]
    rules_md: String,
    #[serde(rename = "rulesVersion")]
    rules_version: String,
    #[serde(rename = "configHash")]
    config_hash: String,
    #[serde(default, rename = "termsVersion")]
    terms_version: String,
}

/// `PUT /v1/growth/admin/competition/rules` (internal token): a window's published rules text. Idempotent.
pub async fn put_rules(State(st): State<AppState>, Tenant(tenant): Tenant, Json(b): Json<RulesBody>) -> ApiResult<Json<Value>> {
    if b.n < 1 {
        return Err(invalid("n", "The window number, from 1."));
    }
    let md = b.rules_md.trim_end().to_string() + "\n";
    if md.len() < 200 || md.len() > 60_000 {
        return Err(invalid("rulesMd", "The full rules text (200 to 60,000 characters)."));
    }
    sqlx::query(
        "INSERT INTO competition_rules (tenant, n, rules_md, rules_version, config_hash, terms_version) VALUES ($1,$2,$3,$4,$5,$6)
         ON CONFLICT (tenant, n) DO UPDATE SET rules_md = EXCLUDED.rules_md, rules_version = EXCLUDED.rules_version, config_hash = EXCLUDED.config_hash, terms_version = EXCLUDED.terms_version, published_at = CASE WHEN competition_rules.rules_md = EXCLUDED.rules_md THEN competition_rules.published_at ELSE now() END",
    )
    .bind(&tenant)
    .bind(b.n)
    .bind(&md)
    .bind(b.rules_version.trim())
    .bind(b.config_hash.trim())
    .bind(b.terms_version.trim())
    .execute(&st.pool)
    .await?;
    Ok(Json(json!({"rules": rules(&st, &tenant, b.n as i64).await?})))
}

#[derive(Deserialize)]
pub struct PauseBody {
    #[serde(default)]
    reason: Option<String>,
}

/// `PUT /v1/growth/admin/competition/pause` (write): the Back Office clears the runner's PAUSE (the runner removes
/// its file on its next run when the mark is newer). Audited.
pub async fn clear_pause(State(st): State<AppState>, s: StaffCtx, Json(b): Json<PauseBody>) -> ApiResult<Json<Value>> {
    s.require(ROLES_WRITE)?;
    let before = load(&st, &s.tenant).await?;
    let now = Utc::now();
    let mut tx = st.pool.begin().await?;
    sqlx::query("UPDATE competitions SET pause_cleared_at = $2, pause_cleared_by = $3, updated_at = $2 WHERE tenant = $1").bind(&s.tenant).bind(now).bind(s.actor().label()).execute(&mut *tx).await?;
    audit::record(&mut *tx, &s.tenant, &s.actor(), "competition.pause_cleared", Some(format!("competition:{}", s.tenant)), Some(json!({"pausedReason": before["status"]["pausedReason"]})), Some(json!({"pauseClearedAt": now})), b.reason.as_deref()).await?;
    tx.commit().await?;
    Ok(Json(full(&st, &s.tenant).await?))
}

#[derive(Deserialize)]
pub struct WindowBody {
    n: i32,
    #[serde(rename = "startsAt")]
    starts_at: DateTime<Utc>,
    #[serde(rename = "endsAt")]
    ends_at: DateTime<Utc>,
    #[serde(rename = "rulesVersion")]
    rules_version: String,
    #[serde(default)]
    entrants: i32,
    #[serde(default)]
    qualified: i32,
    #[serde(default, rename = "paidCashUsd")]
    paid_cash_usd: f64,
    #[serde(default, rename = "revenueFeeUsd")]
    revenue_fee_usd: Option<f64>,
    #[serde(default, rename = "prizeCostUsd")]
    prize_cost_usd: Option<f64>,
    #[serde(default)]
    note: Option<String>,
}

/// `POST /v1/growth/admin/competition/windows` (internal token): a closed window into the history (idempotent per n).
pub async fn post_window(State(st): State<AppState>, Tenant(tenant): Tenant, Json(b): Json<WindowBody>) -> ApiResult<Json<Value>> {
    sqlx::query(
        "INSERT INTO competition_windows (tenant, n, starts_at, ends_at, rules_version, entrants, qualified, paid_cash_usd, revenue_fee_usd, prize_cost_usd, note)
         VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)
         ON CONFLICT (tenant, n) DO UPDATE SET entrants = EXCLUDED.entrants, qualified = EXCLUDED.qualified, paid_cash_usd = EXCLUDED.paid_cash_usd, revenue_fee_usd = EXCLUDED.revenue_fee_usd, prize_cost_usd = EXCLUDED.prize_cost_usd, note = EXCLUDED.note, closed_at = now()",
    )
    .bind(&tenant)
    .bind(b.n)
    .bind(b.starts_at)
    .bind(b.ends_at)
    .bind(&b.rules_version)
    .bind(b.entrants)
    .bind(b.qualified)
    .bind(dec(b.paid_cash_usd))
    .bind(b.revenue_fee_usd.map(dec))
    .bind(b.prize_cost_usd.map(dec))
    .bind(&b.note)
    .execute(&st.pool)
    .await?;
    Ok(Json(json!({"history": history(&st, &tenant).await?})))
}

#[derive(Deserialize)]
pub struct WinnerIn {
    #[serde(rename = "depositTier")]
    deposit_tier: i32,
    position: i32,
    #[serde(rename = "userId")]
    user_id: i64,
    pseudonym: String,
    #[serde(default)]
    lots: f64,
    #[serde(default, rename = "prizeName")]
    prize_name: String,
    #[serde(rename = "awardKind")]
    award_kind: String,
    #[serde(default, rename = "cashUsd")]
    cash_usd: f64,
    #[serde(default, rename = "walletTxn")]
    wallet_txn: Option<String>,
    #[serde(default)]
    replayed: bool,
}

#[derive(Deserialize)]
pub struct WinnersBody {
    n: i32,
    winners: Vec<WinnerIn>,
}

/// `POST /v1/growth/admin/competition/winners` (internal token): the winners of a closed window. Idempotent: a
/// row already marked dispatched keeps its dispatch fields.
pub async fn post_winners(State(st): State<AppState>, Tenant(tenant): Tenant, Json(b): Json<WinnersBody>) -> ApiResult<Json<Value>> {
    if b.winners.len() > 300 {
        return Err(invalid("winners", "At most 300 rows."));
    }
    let mut tx = st.pool.begin().await?;
    for w in &b.winners {
        if !matches!(w.award_kind.as_str(), "prize" | "cash" | "rolled") {
            return Err(invalid("awardKind", "prize, cash or rolled."));
        }
        if !w.pseudonym.starts_with("Trader #") {
            return Err(invalid("pseudonym", "Trader #<n>."));
        }
        let dispatch = if w.award_kind == "prize" { "pending" } else { "n/a" };
        sqlx::query(
            "INSERT INTO competition_entries (tenant, n, deposit_tier, position, user_id, pseudonym, lots, prize_name, award_kind, cash_usd, dispatch_status, wallet_txn, replayed)
             VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13)
             ON CONFLICT (tenant, n, deposit_tier, position) DO UPDATE SET user_id = EXCLUDED.user_id, pseudonym = EXCLUDED.pseudonym, lots = EXCLUDED.lots, prize_name = EXCLUDED.prize_name, award_kind = EXCLUDED.award_kind, cash_usd = EXCLUDED.cash_usd,
               wallet_txn = COALESCE(EXCLUDED.wallet_txn, competition_entries.wallet_txn), replayed = EXCLUDED.replayed OR competition_entries.replayed,
               dispatch_status = CASE WHEN competition_entries.dispatch_status IN ('contacted','dispatched','delivered') THEN competition_entries.dispatch_status ELSE EXCLUDED.dispatch_status END, reported_at = now()",
        )
        .bind(&tenant)
        .bind(b.n)
        .bind(w.deposit_tier)
        .bind(w.position)
        .bind(w.user_id)
        .bind(&w.pseudonym)
        .bind(dec(w.lots))
        .bind(&w.prize_name)
        .bind(&w.award_kind)
        .bind(dec(w.cash_usd))
        .bind(dispatch)
        .bind(w.wallet_txn.as_deref().map(str::trim).filter(|x| !x.is_empty()))
        .bind(w.replayed)
        .execute(&mut *tx)
        .await?;
    }
    tx.commit().await?;
    Ok(Json(json!({"winners": winners(&st, &tenant).await?})))
}

#[derive(Deserialize)]
pub struct DispatchBody {
    #[serde(default)]
    note: Option<String>,
}

/// `POST /v1/growth/admin/competition/winners/{n}/{tier}/{position}/dispatch` (write): the owner marks a physical
/// prize as dispatched. Audited. Physical prizes are never fulfilled by software.
pub async fn dispatch(State(st): State<AppState>, s: StaffCtx, Path((n, tier, position)): Path<(i32, i32, i32)>, Json(b): Json<DispatchBody>) -> ApiResult<Json<Value>> {
    // the same move as fulfilment(status = "dispatched"); kept so an older card keeps working
    s.require(ROLES_WRITE)?;
    let now = Utc::now();
    let mut tx = st.pool.begin().await?;
    let r = sqlx::query("UPDATE competition_entries SET dispatch_status = 'dispatched', dispatched_at = $5, dispatched_by = $6, note = COALESCE($7, note) WHERE tenant = $1 AND n = $2 AND deposit_tier = $3 AND position = $4 AND award_kind = 'prize' RETURNING user_id, prize_name")
        .bind(&s.tenant)
        .bind(n)
        .bind(tier)
        .bind(position)
        .bind(now)
        .bind(s.actor().label())
        .bind(b.note.as_deref().map(str::trim).filter(|x| !x.is_empty()))
        .fetch_optional(&mut *tx)
        .await?;
    let Some(r) = r else {
        return Err(invalid("position", "No physical-prize winner at that window, tier and position."));
    };
    audit::record(&mut *tx, &s.tenant, &s.actor(), "competition.dispatch", Some(format!("competition:{}:{n}:{tier}:{position}", s.tenant)), None, Some(json!({"userId": r.get::<i64, _>("user_id"), "prizeName": r.get::<String, _>("prize_name"), "dispatchedAt": now})), b.note.as_deref()).await?;
    tx.commit().await?;
    Ok(Json(full(&st, &s.tenant).await?))
}

/// Only rank, pseudonym and lots leave the service: whatever else the runner put in a leaderboard row stays inside.
fn public_leaderboard(status: &Value) -> Value {
    let mut out = serde_json::Map::new();
    for t in DEPOSIT_TIERS {
        let key = t.to_string();
        let rows = status["leaderboard"][&key]
            .as_array()
            .map(|a| {
                a.iter()
                    .take(10)
                    .filter_map(|r| {
                        let name = r["name"].as_str()?;
                        if !name.starts_with("Trader #") {
                            return None;
                        }
                        Some(json!({"rank": r["rank"], "name": name, "lots": r["lots"]}))
                    })
                    .collect::<Vec<_>>()
            })
            .unwrap_or_default();
        out.insert(key, json!(rows));
    }
    Value::Object(out)
}

/// `GET /public/competition` (no token): the window, prize names per tier (never costs), the anonymised
/// leaderboard, the published rules text. No client data.
pub async fn public_status(State(st): State<AppState>) -> ApiResult<Json<Value>> {
    let tenant = "ezymex";
    let v = load(&st, tenant).await?;
    let all = prizes(&st, tenant).await?;
    let n = v["window"]["n"].as_i64().unwrap_or(1);
    let status = &v["status"];
    let tiers = DEPOSIT_TIERS
        .iter()
        .map(|t| {
            let st_tier = status["tiers"].as_array().and_then(|a| a.iter().find(|x| x["depositUsd"].as_i64() == Some(*t))).cloned().unwrap_or(Value::Null);
            let rows = all
                .iter()
                .filter(|p| p["depositTier"].as_i64() == Some(*t) && p["active"].as_bool().unwrap_or(true))
                .map(|p| {
                    let (from, to) = (p["positionFrom"].as_i64().unwrap_or(1), p["positionTo"].as_i64().unwrap_or(1));
                    // an uploaded image travels as `media:<id>`; the website proxies it (no token, no client data)
                    let image = match (p["image"].as_str(), p["mediaId"].as_str()) {
                        (Some(path), _) if !path.is_empty() => json!(path),
                        (_, Some(id)) if !id.is_empty() => json!(format!("media:{id}")),
                        _ => Value::Null,
                    };
                    json!({"positionFrom": from, "positionTo": to, "positionLabel": position_label(from, to), "name": p["name"], "image": image, "icon": p["icon"]})
                })
                .collect::<Vec<_>>();
            // the gate is a published outcome: only a closed window's final value is shown to the public
            let gate = if st_tier["gateFinal"].as_bool().unwrap_or(false) { st_tier["gate"].clone() } else { json!("n/a") };
            json!({"depositUsd": t, "entrants": st_tier["entrants"].as_i64().unwrap_or(0), "qualified": st_tier["qualified"].as_i64().unwrap_or(0), "gate": gate, "prizes": rows})
        })
        .collect::<Vec<_>>();
    Ok(Json(json!({
        "state": v["state"],
        "closedNowAt": v["closedNowAt"],
        "window": v["window"],
        "day": status["day"],
        "updatedAt": status["updatedAt"],
        "tiers": tiers,
        "leaderboard": public_leaderboard(status),
        "eligibilityLine": ELIGIBILITY_LINE,
        "termsLine": TERMS_LINE,
        "rules": rules(&st, tenant, n).await?,
    })))
}

/// `GET /public/competition/media/{id}` (no token): a prize image the owner uploaded, for the marketing site to
/// proxy. Only an id that a competition prize row carries is served - no other uploaded image is public.
pub async fn public_media(State(st): State<AppState>, Path(id): Path<String>, headers: axum::http::HeaderMap) -> ApiResult<Response> {
    if !crate::media::valid_id(&id) {
        return Err(crate::error::ApiError::NotFound);
    }
    let used: Option<i64> = sqlx::query_scalar("SELECT 1 FROM competition_prizes WHERE media_id = $1 LIMIT 1").bind(&id).fetch_optional(&st.pool).await?;
    if used.is_none() {
        return Err(crate::error::ApiError::NotFound);
    }
    let (bytes, mime, sha) = crate::media::read(&st, &id).await?;
    let inm = headers.get(axum::http::header::IF_NONE_MATCH).and_then(|v| v.to_str().ok());
    Ok(crate::media::response(&id, bytes, &mime, &sha, inm))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn position_labels() {
        assert_eq!(position_label(1, 1), "1st");
        assert_eq!(position_label(2, 2), "2nd");
        assert_eq!(position_label(3, 3), "3rd");
        assert_eq!(position_label(4, 4), "4th");
        assert_eq!(position_label(11, 11), "11th");
        assert_eq!(position_label(21, 21), "21st");
        assert_eq!(position_label(2, 10), "2nd–10th");
    }

    #[test]
    fn the_public_leaderboard_keeps_only_rank_name_lots_and_pseudonyms() {
        let status = json!({"leaderboard": {"100": [{"rank": 1, "name": "Trader #7", "lots": 12.4, "userId": 55, "email": "x"}, {"rank": 2, "name": "Real Name", "lots": 3}], "300": []}});
        let lb = public_leaderboard(&status);
        assert_eq!(lb["100"], json!([{"rank": 1, "name": "Trader #7", "lots": 12.4}]));
        assert_eq!(lb["300"], json!([]));
        assert_eq!(lb["1000"], json!([]));
        assert!(!lb.to_string().contains("userId"));
    }
}
