//! Trading Competition over HTTP (the real router on a local port) against a throw-away database
//! (GROWTH_TEST_DATABASE_URL, default :5433; skipped without PostgreSQL): the seeded prize table, the owner's
//! moves and prize edits (validated, audited), the runner's status / rules / windows / winners feed, the dispatch
//! mark, and the tokenless public status that never carries an id or a cost.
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
        eprintln!("skipping competition DB tests: no PostgreSQL at {base}");
        return None;
    }
    let n = N.fetch_add(1, Ordering::SeqCst);
    let name = format!("ezymex_growth_cptest_{}_{n}", std::process::id());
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
        self.http.request(method, format!("{}{path}", self.base)).header("x-ezymex-tenant", "ezymex").header("x-ezymex-service", "competition-runner")
    }
    async fn audit_rows(&self, action: &str) -> Vec<(String, Option<String>)> {
        sqlx::query_as::<_, (String, Option<String>)>("SELECT actor, note FROM audit_log WHERE action = $1 ORDER BY id").bind(action).fetch_all(&self.st.pool).await.unwrap()
    }
}

async fn v(r: reqwest::Response) -> (u16, Value) {
    let s = r.status().as_u16();
    (s, r.json().await.unwrap_or(Value::Null))
}

const RULES: &str = "# Trading Competition — rules (window 1)\n\n**Window.** 1 December 2026, 00:00:00 to 30 December 2026, 23:59:59, server time (GMT+3). Ezymex may end a window early by notice in the Client Area.\n\n**Entry.** Your first-ever deposit, credited inside the window, enters you in the tier it reaches; later deposits never move a client up.\n\n**Ranking.** Qualifying lots in the window, the Lot Rewards qualification.\n\n---\n\nRules version `competition-rules-v1` · config hash `abc` · terms `comp-terms-v1`.\n";

#[tokio::test]
async fn the_seeded_prize_table_and_the_owner_moves() {
    let Some(e) = env().await else { return };
    let (s, body) = v(e.staff(reqwest::Method::GET, "/v1/growth/admin/competition", "viewer").send().await.unwrap()).await;
    assert_eq!(s, 200, "{body}");
    assert_eq!(body["state"], "running");
    let prizes = body["prizes"].as_array().unwrap();
    assert_eq!(prizes.len(), 9, "the launch placeholder table");
    assert_eq!(prizes[0]["depositTier"], 100);
    assert_eq!(prizes[0]["name"], "Royal Enfield Continental GT 650");
    // the migration seeds a conservative estimate so physical awards can work from day one; the owner confirms it
    assert_eq!(prizes[0]["prizeCostUsd"], json!(4500.0));
    assert_eq!(prizes[0]["costSource"], "estimate");
    assert_eq!(prizes[0]["windowFrom"], 1);
    assert_eq!(prizes[0]["active"], true);
    let by_name = |n: &str| prizes.iter().find(|p| p["name"] == n).cloned().unwrap_or_default();
    assert_eq!(by_name("Mercedes")["prizeCostUsd"], json!(75000.0));
    assert_eq!(by_name("PlayStation 5")["prizeCostUsd"], json!(650.0));
    assert_eq!(by_name("Luxury cruise trip")["prizeCostUsd"], json!(1500.0), "per position (2nd-10th = nine of them)");
    assert_eq!(body["settings"]["next"], json!({}));
    assert_eq!(body["entrants"], json!([]));
    assert!(body["status"]["fairPlayGrounds"].as_array().unwrap().iter().any(|g| g == "latency arbitrage"));
    assert_eq!(body["history"], json!([]));
    assert_eq!(body["winners"], json!([]));

    // a reader cannot flip the switch; closed_now needs the clause
    let (s, _) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/competition/state", "viewer").json(&json!({"state": "closing"})).send().await.unwrap()).await;
    assert_eq!(s, 403);
    let (s, body) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/competition/state", "admin").json(&json!({"state": "closed_now", "reason": "t"})).send().await.unwrap()).await;
    assert_eq!(s, 422, "{body}");
    // running -> closing (audited) -> running
    let (s, body) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/competition/state", "admin").json(&json!({"state": "closing", "reason": "owner test"})).send().await.unwrap()).await;
    assert_eq!(s, 200, "{body}");
    assert_eq!(body["state"], "closing");
    let (s, _) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/competition/state", "admin").json(&json!({"state": "running"})).send().await.unwrap()).await;
    assert_eq!(s, 200);
    let rows = e.audit_rows("competition.state").await;
    assert_eq!(rows.len(), 2);
    assert_eq!(rows[0].1.as_deref(), Some("owner test"));
    e.drop().await;
}

#[tokio::test]
async fn the_prize_table_is_validated_replaced_and_audited() {
    let Some(e) = env().await else { return };
    let bad = [
        json!({"prizes": [{"depositTier": 250, "positionFrom": 1, "positionTo": 1, "name": "x"}]}),
        json!({"prizes": [{"depositTier": 100, "positionFrom": 2, "positionTo": 1, "name": "x"}]}),
        json!({"prizes": [{"depositTier": 100, "positionFrom": 1, "positionTo": 1, "name": ""}]}),
        json!({"prizes": [{"depositTier": 100, "positionFrom": 1, "positionTo": 1, "name": "x", "image": "https://other.site/a.png"}]}),
        json!({"prizes": [{"depositTier": 100, "positionFrom": 1, "positionTo": 1, "name": "x", "icon": "rocket"}]}),
        json!({"prizes": [{"depositTier": 100, "positionFrom": 1, "positionTo": 1, "name": "x"}, {"depositTier": 100, "positionFrom": 1, "positionTo": 3, "name": "y"}]}),
        json!({"prizes": []}),
    ];
    for b in bad {
        let (s, body) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/competition/prizes", "marketing").json(&b).send().await.unwrap()).await;
        assert_eq!(s, 422, "{b} -> {body}");
    }
    let ok = json!({"reason": "launch costs", "prizes": [
        {"depositTier": 100, "positionFrom": 1, "positionTo": 1, "name": "Royal Enfield Continental GT 650", "prizeCostUsd": 3800, "icon": "bike"},
        {"depositTier": 100, "positionFrom": 2, "positionTo": 10, "name": "Luxury cruise trip", "prizeCostUsd": 900, "image": "/images/competition/cruise.png"},
        {"depositTier": 1000, "positionFrom": 1, "positionTo": 1, "name": "Mercedes", "icon": "car"}
    ]});
    let (s, body) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/competition/prizes", "marketing").json(&ok).send().await.unwrap()).await;
    assert_eq!(s, 200, "{body}");
    let prizes = body["prizes"].as_array().unwrap();
    assert_eq!(prizes.len(), 3, "the table is replaced as a whole");
    assert_eq!(prizes[0]["prizeCostUsd"], json!(3800.0));
    assert_eq!(prizes[1]["image"], "/images/competition/cruise.png");
    assert!(prizes[2]["prizeCostUsd"].is_null());
    let rows = e.audit_rows("competition.prizes").await;
    assert_eq!(rows.len(), 1);
    assert_eq!(rows[0].1.as_deref(), Some("launch costs"));
    e.drop().await;
}

#[tokio::test]
async fn the_runner_feeds_status_rules_windows_and_winners_and_the_owner_dispatches() {
    let Some(e) = env().await else { return };
    let (s, body) = v(e.internal(reqwest::Method::PUT, "/v1/growth/admin/competition/status")
        .json(&json!({"window": {"n": 1, "start": "2026-12-01T00:00:00+03:00", "end": "2026-12-30T23:59:59+03:00", "rulesVersion": "competition-rules-v1", "allowEarlyClose": true},
                      "status": {"day": 3, "endDay": 30, "entrants": 12, "qualified": 4, "tiers": [{"depositUsd": 100, "entrants": 12, "qualified": 4, "feeRevenueUsd": 410.5, "prizeCostUsd": null, "prizeCostKnown": false, "cover": null, "coverTone": "n/a", "gate": "cash", "gateFinal": false}],
                                 "leaderboard": {"100": [{"rank": 1, "name": "Trader #7", "lots": 12.4, "userId": 55}]}, "paused": false}}))
        .send().await.unwrap()).await;
    assert_eq!(s, 200, "{body}");
    assert_eq!(body["status"]["entrants"], 12);
    // the clause is there now: closed_now works
    let (s, body) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/competition/state", "marketing").json(&json!({"state": "closed_now", "reason": "incident"})).send().await.unwrap()).await;
    assert_eq!(s, 200, "{body}");
    assert!(body["closedNowAt"].is_string());
    // the runner closes after the final award run
    let (s, body) = v(e.internal(reqwest::Method::PUT, "/v1/growth/admin/competition/status").json(&json!({"state": "closed"})).send().await.unwrap()).await;
    assert_eq!(s, 200, "{body}");
    assert_eq!(body["state"], "closed");
    // rules text: validated, idempotent
    let (s, body) = v(e.internal(reqwest::Method::PUT, "/v1/growth/admin/competition/rules").json(&json!({"n": 1, "rulesMd": "short", "rulesVersion": "v", "configHash": "h"})).send().await.unwrap()).await;
    assert_eq!(s, 422, "{body}");
    let (s, body) = v(e.internal(reqwest::Method::PUT, "/v1/growth/admin/competition/rules").json(&json!({"n": 1, "rulesMd": RULES, "rulesVersion": "competition-rules-v1", "configHash": "abc", "termsVersion": "comp-terms-v1"})).send().await.unwrap()).await;
    assert_eq!(s, 200, "{body}");
    assert_eq!(body["rules"]["termsVersion"], "comp-terms-v1");
    // a closed window into the history, idempotent
    for _ in 0..2 {
        let (s, _) = v(e.internal(reqwest::Method::POST, "/v1/growth/admin/competition/windows").json(&json!({"n": 1, "startsAt": "2026-12-01T00:00:00+03:00", "endsAt": "2026-12-30T23:59:59+03:00", "rulesVersion": "competition-rules-v1", "entrants": 12, "qualified": 4, "paidCashUsd": 102.6, "revenueFeeUsd": 410.5, "prizeCostUsd": 0})).send().await.unwrap()).await;
        assert_eq!(s, 200);
    }
    // winners: pseudonyms only, a physical prize is pending dispatch, cash rows are n/a
    let (s, body) = v(e.internal(reqwest::Method::POST, "/v1/growth/admin/competition/winners").json(&json!({"n": 1, "winners": [{"depositTier": 100, "position": 1, "userId": 55, "pseudonym": "Real Name", "lots": 12.4, "prizeName": "x", "awardKind": "prize"}]})).send().await.unwrap()).await;
    assert_eq!(s, 422, "{body}");
    let (s, body) = v(e.internal(reqwest::Method::POST, "/v1/growth/admin/competition/winners").json(&json!({"n": 1, "winners": [
        {"depositTier": 100, "position": 1, "userId": 55, "pseudonym": "Trader #7", "lots": 12.4, "prizeName": "Royal Enfield Continental GT 650", "awardKind": "prize"},
        {"depositTier": 100, "position": 2, "userId": 56, "pseudonym": "Trader #3", "lots": 8.0, "prizeName": "Luxury cruise trip", "awardKind": "cash", "cashUsd": 61.5}
    ]})).send().await.unwrap()).await;
    assert_eq!(s, 200, "{body}");
    let w = body["winners"].as_array().unwrap();
    assert_eq!(w[0]["dispatchStatus"], "pending");
    assert_eq!(w[1]["dispatchStatus"], "n/a");
    // the owner marks the physical prize dispatched (audited); the cash row cannot be "dispatched"
    let (s, body) = v(e.staff(reqwest::Method::POST, "/v1/growth/admin/competition/winners/1/100/2/dispatch", "admin").json(&json!({"note": "x"})).send().await.unwrap()).await;
    assert_eq!(s, 422, "{body}");
    let (s, body) = v(e.staff(reqwest::Method::POST, "/v1/growth/admin/competition/winners/1/100/1/dispatch", "admin").json(&json!({"note": "courier AWB 123"})).send().await.unwrap()).await;
    assert_eq!(s, 200, "{body}");
    assert_eq!(body["winners"][0]["dispatchStatus"], "dispatched");
    assert_eq!(body["history"].as_array().unwrap().len(), 1);
    assert_eq!(e.audit_rows("competition.dispatch").await.len(), 1);
    // a re-report of the same winners keeps the dispatch mark
    let (s, body) = v(e.internal(reqwest::Method::POST, "/v1/growth/admin/competition/winners").json(&json!({"n": 1, "winners": [{"depositTier": 100, "position": 1, "userId": 55, "pseudonym": "Trader #7", "lots": 12.4, "prizeName": "Royal Enfield Continental GT 650", "awardKind": "prize"}]})).send().await.unwrap()).await;
    assert_eq!(s, 200, "{body}");
    assert_eq!(body["winners"][0]["dispatchStatus"], "dispatched");
    // the owner can start a fresh window from closed
    let (s, _) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/competition/state", "admin").json(&json!({"state": "running"})).send().await.unwrap()).await;
    assert_eq!(s, 200);
    e.drop().await;
}

#[tokio::test]
async fn the_public_status_needs_no_token_and_carries_no_id_cost_or_name() {
    let Some(e) = env().await else { return };
    let (s, _) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/competition/prizes", "marketing").json(&json!({"prizes": [
        {"depositTier": 100, "positionFrom": 1, "positionTo": 1, "name": "Royal Enfield Continental GT 650", "prizeCostUsd": 3800, "icon": "bike"},
        {"depositTier": 100, "positionFrom": 2, "positionTo": 10, "name": "Luxury cruise trip", "prizeCostUsd": 900, "icon": "ship"}
    ]})).send().await.unwrap()).await;
    assert_eq!(s, 200);
    let (s, _) = v(e.internal(reqwest::Method::PUT, "/v1/growth/admin/competition/status")
        .json(&json!({"window": {"n": 1, "start": "2026-12-01T00:00:00+03:00", "end": "2026-12-30T23:59:59+03:00", "rulesVersion": "competition-rules-v1", "allowEarlyClose": true},
                      "status": {"day": 3, "tiers": [{"depositUsd": 100, "entrants": 12, "qualified": 4, "feeRevenueUsd": 410.5, "prizeCostUsd": 4700, "gate": "cash", "gateFinal": false}],
                                 "leaderboard": {"100": [{"rank": 1, "name": "Trader #7", "lots": 12.4, "userId": 55, "email": "a@b"}, {"rank": 2, "name": "Jane Doe", "lots": 1}]}}}))
        .send().await.unwrap()).await;
    assert_eq!(s, 200);
    let (s, _) = v(e.internal(reqwest::Method::PUT, "/v1/growth/admin/competition/rules").json(&json!({"n": 1, "rulesMd": RULES, "rulesVersion": "competition-rules-v1", "configHash": "abc", "termsVersion": "comp-terms-v1"})).send().await.unwrap()).await;
    assert_eq!(s, 200);
    let (s, body) = v(e.http.get(format!("{}/public/competition", e.base)).send().await.unwrap()).await;
    assert_eq!(s, 200, "{body}");
    assert_eq!(body["state"], "running");
    assert_eq!(body["window"]["n"], 1);
    assert_eq!(body["day"], 3);
    let tiers = body["tiers"].as_array().unwrap();
    assert_eq!(tiers.len(), 3);
    assert_eq!(tiers[0]["depositUsd"], 100);
    assert_eq!(tiers[0]["entrants"], 12);
    assert_eq!(tiers[0]["gate"], "n/a", "the gate is published only once a window closed (gateFinal)");
    assert_eq!(tiers[0]["prizes"][1]["positionLabel"], "2nd–10th");
    assert_eq!(tiers[0]["prizes"][0]["icon"], "bike");
    assert_eq!(tiers[1]["prizes"], json!([]));
    assert_eq!(body["leaderboard"]["100"], json!([{"rank": 1, "name": "Trader #7", "lots": 12.4}]));
    assert_eq!(body["rules"]["termsVersion"], "comp-terms-v1");
    assert_eq!(body["eligibilityLine"], "Self-directed retail accounts only. IB-referred and managed accounts are not eligible.");
    let text = body.to_string();
    for forbidden in ["prizeCostUsd", "3800", "userId", "email", "Jane Doe", "feeRevenueUsd"] {
        assert!(!text.contains(forbidden), "public payload leaks {forbidden}: {text}");
    }
    e.drop().await;
}

#[tokio::test]
async fn lot_rewards_prize_labels_are_owner_set_and_published_with_the_rules() {
    let Some(e) = env().await else { return };
    let (s, body) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/lot-rewards/prize-labels", "marketing").json(&json!({"labels": {"5": "x"}})).send().await.unwrap()).await;
    assert_eq!(s, 422, "{body}");
    let (s, body) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/lot-rewards/prize-labels", "marketing").json(&json!({"labels": {"2": "MacBook Air", "3": "  ", "4": "iPhone"}, "reason": "trade to win"})).send().await.unwrap()).await;
    assert_eq!(s, 200, "{body}");
    assert_eq!(body["prizeLabels"], json!({"2": "MacBook Air", "4": "iPhone"}));
    assert_eq!(e.audit_rows("lot_rewards.prize_labels").await.len(), 1);
    // the runner publishes a cycle's text with the labels it rendered; the public status carries them
    let md = "x".repeat(300);
    let (s, body) = v(e.internal(reqwest::Method::PUT, "/v1/growth/admin/lot-rewards/rules").json(&json!({"n": 2, "rulesMd": md, "rulesVersion": "cycle-1-rules-v1", "configHash": "d589602c8b69", "termsVersion": "terms-v4", "prizeLabels": {"2": "MacBook Air"}})).send().await.unwrap()).await;
    assert_eq!(s, 200, "{body}");
    assert_eq!(body["rules"]["prizeLabels"], json!({"2": "MacBook Air"}));
    let (s, _) = v(e.internal(reqwest::Method::PUT, "/v1/growth/admin/lot-rewards/status").json(&json!({"cycle": {"n": 2, "start": "2026-12-20T00:00:00+03:00", "end": "2027-01-09T23:59:59+03:00", "rulesVersion": "cycle-1-rules-v1", "allowEarlyClose": true}})).send().await.unwrap()).await;
    assert_eq!(s, 200);
    let (s, body) = v(e.http.get(format!("{}/public/lot-rewards", e.base)).send().await.unwrap()).await;
    assert_eq!(s, 200);
    assert_eq!(body["rules"]["prizeLabels"], json!({"2": "MacBook Air"}));
    e.drop().await;
}
