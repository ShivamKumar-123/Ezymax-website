//! Lot Rewards switch over HTTP (the real router on a local port) against a throw-away database
//! (GROWTH_TEST_DATABASE_URL, default :5433; skipped without PostgreSQL): the default state, the owner's allowed and
//! refused moves (closed_now needs the cycle's early-close clause), the audit rows, the runner's status feed and
//! cycle history, the tokenless public status, and the roles.
use growth::config::Config;
use growth::state::AppState;
use growth::{api, db};
use serde_json::{Value, json};
use sqlx::ConnectOptions;
use sqlx::postgres::PgConnectOptions;
use std::str::FromStr;
use std::sync::atomic::{AtomicUsize, Ordering};

static N: AtomicUsize = AtomicUsize::new(0);

struct Env {
    base: String,
    http: reqwest::Client,
    st: AppState,
    admin: PgConnectOptions,
    name: String,
}

async fn env() -> Option<Env> {
    let base = std::env::var("GROWTH_TEST_DATABASE_URL").unwrap_or_else(|_| "postgres://postgres@127.0.0.1:5433/postgres".into());
    let admin = PgConnectOptions::from_str(&base).ok()?.database("postgres");
    if admin.connect().await.is_err() {
        eprintln!("skipping lot_rewards DB tests: no PostgreSQL at {base}");
        return None;
    }
    let n = N.fetch_add(1, Ordering::SeqCst);
    let name = format!("ezymex_growth_lrtest_{}_{n}", std::process::id());
    let url = admin.clone().database(&name).to_url_lossy().to_string();
    let pool = db::connect(&url).await.expect("create + migrate");
    db::seed(&pool, "ezymex").await.unwrap();
    let cfg = Config::for_tests(&url);
    let st = AppState::new(pool, cfg);
    let l = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let addr = format!("http://{}", l.local_addr().unwrap());
    let app = api::router(st.clone());
    tokio::spawn(async move { axum::serve(l, app).await.unwrap() });
    Some(Env { base: addr, http: reqwest::Client::new(), st, admin, name })
}

impl Env {
    async fn drop(self) {
        self.st.pool.close().await;
        if let Ok(mut c) = self.admin.connect().await {
            let _ = sqlx::query(sqlx::AssertSqlSafe(format!("DROP DATABASE IF EXISTS \"{}\" WITH (FORCE)", self.name))).execute(&mut c).await;
        }
    }
    fn staff(&self, method: reqwest::Method, path: &str, role: &str) -> reqwest::RequestBuilder {
        self.http.request(method, format!("{}{path}", self.base)).header("x-ezymex-staff-id", "7").header("x-ezymex-staff-role", role).header("x-ezymex-staff-name", "Mira%20Shah")
    }
    fn internal(&self, method: reqwest::Method, path: &str) -> reqwest::RequestBuilder {
        self.http.request(method, format!("{}{path}", self.base)).header("x-ezymex-tenant", "ezymex").header("x-ezymex-service", "lot-rewards-runner")
    }
    async fn audit_rows(&self, action: &str) -> Vec<(String, Option<String>)> {
        sqlx::query_as::<_, (String, Option<String>)>("SELECT actor, note FROM audit_log WHERE action = $1 ORDER BY id").bind(action).fetch_all(&self.st.pool).await.unwrap()
    }
}

async fn v(r: reqwest::Response) -> (u16, Value) {
    let s = r.status().as_u16();
    (s, r.json().await.unwrap_or(Value::Null))
}

#[tokio::test]
async fn default_is_running_and_the_owner_moves_are_the_published_ones() {
    let Some(e) = env().await else { return };
    let (s, body) = v(e.staff(reqwest::Method::GET, "/v1/growth/admin/lot-rewards", "viewer").send().await.unwrap()).await;
    assert_eq!(s, 200, "{body}");
    assert_eq!(body["state"], "running");
    assert_eq!(body["history"], json!([]));

    // a reader cannot flip the switch
    let (s, _) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/lot-rewards/state", "viewer").json(&json!({"state": "closing"})).send().await.unwrap()).await;
    assert_eq!(s, 403);

    // closed_now without the clause is refused with the reason
    let (s, body) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/lot-rewards/state", "admin").json(&json!({"state": "closed_now", "reason": "test"})).send().await.unwrap()).await;
    assert_eq!(s, 422, "{body}");
    assert!(body["error"]["message"].as_str().unwrap_or("").contains("early-termination"), "{body}");

    // running -> closing, audited with the reason; closing -> running again
    let (s, body) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/lot-rewards/state", "admin").json(&json!({"state": "closing", "reason": "owner test"})).send().await.unwrap()).await;
    assert_eq!(s, 200, "{body}");
    assert_eq!(body["state"], "closing");
    assert!(body["changedBy"].as_str().unwrap().contains("staff:7"));
    let (s, _) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/lot-rewards/state", "admin").json(&json!({"state": "closed"})).send().await.unwrap()).await;
    assert_eq!(s, 422, "closing -> closed is the runner's move, not the owner's");
    let (s, body) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/lot-rewards/state", "admin").json(&json!({"state": "running"})).send().await.unwrap()).await;
    assert_eq!(s, 200, "{body}");
    assert_eq!(body["state"], "running");
    let rows = e.audit_rows("lot_rewards.state").await;
    assert_eq!(rows.len(), 2);
    assert_eq!(rows[0].1.as_deref(), Some("owner test"));
    e.drop().await;
}

#[tokio::test]
async fn the_runner_feeds_status_and_history_and_the_clause_unlocks_closed_now() {
    let Some(e) = env().await else { return };
    // the runner publishes the cycle and the live numbers (internal token route: no staff headers)
    let (s, body) = v(e.internal(reqwest::Method::PUT, "/v1/growth/admin/lot-rewards/status")
        .json(&json!({"cycle": {"n": 2, "start": "2026-12-20T00:00:00+03:00", "end": "2027-01-09T23:59:59+03:00", "rulesVersion": "cycle-1-rules-v1", "allowEarlyClose": true}, "status": {"day": 3, "enrolled": 34, "active": 9, "completers": 0, "poolUsed": 0, "poolCap": 1500, "nextPayout": "2027-01-10", "paused": false}}))
        .send().await.unwrap()).await;
    assert_eq!(s, 200, "{body}");
    assert_eq!(body["status"]["enrolled"], 34);
    assert!(body["status"]["updatedAt"].is_string());
    // now the clause is there: closed_now works and records the instant
    let (s, body) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/lot-rewards/state", "marketing").json(&json!({"state": "closed_now", "reason": "incident"})).send().await.unwrap()).await;
    assert_eq!(s, 200, "{body}");
    assert_eq!(body["state"], "closed_now");
    assert!(body["closedNowAt"].is_string());
    // the owner cannot reopen from closed_now; the runner closes it after the final payout
    let (s, _) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/lot-rewards/state", "admin").json(&json!({"state": "running"})).send().await.unwrap()).await;
    assert_eq!(s, 422);
    let (s, body) = v(e.internal(reqwest::Method::PUT, "/v1/growth/admin/lot-rewards/status").json(&json!({"state": "closed"})).send().await.unwrap()).await;
    assert_eq!(s, 200, "{body}");
    assert_eq!(body["state"], "closed");
    assert_eq!(body["changedBy"], "system");
    // a closed cycle lands in the history, idempotently
    for _ in 0..2 {
        let (s, _) = v(e.internal(reqwest::Method::POST, "/v1/growth/admin/lot-rewards/cycles").json(&json!({"n": 1, "startsAt": "2026-11-29T00:00:00+03:00", "endsAt": "2026-12-19T23:59:59+03:00", "rulesVersion": "cycle-1-rules-v1", "enrolled": 34, "completers": 3, "paidUsd": 135.0, "revenueFeeUsd": 1200.5, "realisedCover": 8.9})).send().await.unwrap()).await;
        assert_eq!(s, 200);
    }
    let (_, body) = v(e.staff(reqwest::Method::GET, "/v1/growth/admin/lot-rewards", "finance").send().await.unwrap()).await;
    assert_eq!(body["history"].as_array().unwrap().len(), 1);
    assert_eq!(body["history"][0]["completers"], 3);
    // the owner can start a fresh cycle from closed
    let (s, body) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/lot-rewards/state", "admin").json(&json!({"state": "running"})).send().await.unwrap()).await;
    assert_eq!(s, 200, "{body}");
    e.drop().await;
}

#[tokio::test]
async fn the_public_status_needs_no_token_and_carries_no_client_data() {
    let Some(e) = env().await else { return };
    let (s, body) = v(e.http.get(format!("{}/public/lot-rewards", e.base)).send().await.unwrap()).await;
    assert_eq!(s, 200, "{body}");
    assert_eq!(body["state"], "running");
    assert!(body.get("history").is_none() && body.get("status").is_none());
    assert!(body["rules"].is_null(), "no rules text until the runner pushes one");
    e.drop().await;
}

#[tokio::test]
async fn the_runner_pushes_the_rules_text_and_the_public_status_serves_the_live_cycles() {
    let Some(e) = env().await else { return };
    let md1 = format!("# Lot Rewards — rules (cycle 1)\n\n**Campaign period.** 29 November 2026 to 19 December 2026.\n{}", "x".repeat(300));
    let md2 = format!("# Lot Rewards — rules (cycle 2)\n\n**Campaign period.** 20 December 2026 to 9 January 2027. Ezymex may end a cycle early by notice in the Client Area.\n{}", "y".repeat(300));
    for (n, md) in [(1, &md1), (2, &md2)] {
        let (s, body) = v(e.internal(reqwest::Method::PUT, "/v1/growth/admin/lot-rewards/rules").json(&json!({"n": n, "rulesMd": md, "rulesVersion": "cycle-1-rules-v1", "configHash": "d589602c8b69", "termsVersion": format!("terms-v{n}")})).send().await.unwrap()).await;
        assert_eq!(s, 200, "{body}");
        assert_eq!(body["rules"]["n"], n);
        assert_eq!(body["rules"]["termsVersion"], format!("terms-v{n}"));
    }
    // a too-short text is refused; a re-push of the same text keeps publishedAt
    let (s, _) = v(e.internal(reqwest::Method::PUT, "/v1/growth/admin/lot-rewards/rules").json(&json!({"n": 3, "rulesMd": "short", "rulesVersion": "v", "configHash": "h"})).send().await.unwrap()).await;
    assert_eq!(s, 422);
    let (_, first) = v(e.http.get(format!("{}/public/lot-rewards", e.base)).send().await.unwrap()).await;
    assert_eq!(first["rules"]["n"], 1, "no cycle block yet: cycle 1");
    assert_eq!(first["rules"]["termsVersion"], "terms-v1");
    assert_eq!(first["rules"]["md"].as_str().unwrap(), format!("{}\n", md1.trim_end()));
    let (s, _) = v(e.internal(reqwest::Method::PUT, "/v1/growth/admin/lot-rewards/rules").json(&json!({"n": 1, "rulesMd": md1, "rulesVersion": "cycle-1-rules-v1", "configHash": "d589602c8b69"})).send().await.unwrap()).await;
    assert_eq!(s, 200);
    let (_, again) = v(e.http.get(format!("{}/public/lot-rewards", e.base)).send().await.unwrap()).await;
    assert_eq!(again["rules"]["publishedAt"], first["rules"]["publishedAt"]);
    // the runner rolls to cycle 2: the public text follows the cycle block
    let (s, _) = v(e.internal(reqwest::Method::PUT, "/v1/growth/admin/lot-rewards/status").json(&json!({"cycle": {"n": 2, "start": "2026-12-20T00:00:00+03:00", "end": "2027-01-09T23:59:59+03:00", "rulesVersion": "cycle-1-rules-v1", "allowEarlyClose": true}})).send().await.unwrap()).await;
    assert_eq!(s, 200);
    let (_, body) = v(e.http.get(format!("{}/public/lot-rewards", e.base)).send().await.unwrap()).await;
    assert_eq!(body["rules"]["n"], 2);
    assert!(body["rules"]["md"].as_str().unwrap().contains("end a cycle early"));
    assert_eq!(body["rules"]["configHash"], "d589602c8b69");
    assert_eq!(body["rules"]["termsVersion"], "terms-v2", "the text label follows the cycle; the rules version does not");
    assert_eq!(body["cycle"]["rulesVersion"], "cycle-1-rules-v1");
    e.drop().await;
}

#[tokio::test]
async fn the_back_office_clears_a_pause_with_an_audit_row_and_readers_cannot() {
    let Some(e) = env().await else { return };
    let (s, _) = v(e.internal(reqwest::Method::PUT, "/v1/growth/admin/lot-rewards/status").json(&json!({"status": {"paused": true, "pausedReason": "payout: the two finance.csv runs differ"}})).send().await.unwrap()).await;
    assert_eq!(s, 200);
    let (s, _) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/lot-rewards/pause", "viewer").json(&json!({"reason": "no"})).send().await.unwrap()).await;
    assert_eq!(s, 403);
    let (s, body) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/lot-rewards/pause", "admin").json(&json!({"reason": "mismatch understood: export timing; re-run"})).send().await.unwrap()).await;
    assert_eq!(s, 200, "{body}");
    assert!(body["pauseClearedAt"].is_string());
    assert!(body["pauseClearedBy"].as_str().unwrap().contains("staff:7"));
    assert_eq!(body["status"]["paused"], true, "the status stays paused until the runner's next run removes the file");
    let rows = e.audit_rows("lot_rewards.pause_cleared").await;
    assert_eq!(rows.len(), 1);
    assert_eq!(rows[0].1.as_deref(), Some("mismatch understood: export timing; re-run"));
    e.drop().await;
}
