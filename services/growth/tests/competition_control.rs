//! Owner control over the Trading Competition: the prize scopes (the open window's published set never changes,
//! a structural change is the next window's), cost sources, the next-window settings, the entrants feed with the
//! owner's disqualifications, winner fulfilment, the rules preview, and the roles. Skipped without PostgreSQL.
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
        eprintln!("skipping competition control tests: no PostgreSQL at {base}");
        return None;
    }
    let n = N.fetch_add(1, Ordering::SeqCst);
    let name = format!("ezymex_growth_cctest_{}_{n}", std::process::id());
    let url = admin.clone().database(&name).to_url_lossy().to_string();
    let pool = db::connect(&url).await.expect("create + migrate");
    db::seed(&pool, "ezymex").await.unwrap();
    let st = AppState::new(pool, Config::for_tests(&url));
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
    async fn audit(&self, action: &str) -> Vec<(String, Option<String>)> {
        sqlx::query_as::<_, (String, Option<String>)>("SELECT actor, note FROM audit_log WHERE action = $1 ORDER BY id").bind(action).fetch_all(&self.st.pool).await.unwrap()
    }
    async fn get(&self) -> Value {
        v(self.staff(reqwest::Method::GET, "/v1/growth/admin/competition", "admin").send().await.unwrap()).await.1
    }
}

async fn v(r: reqwest::Response) -> (u16, Value) {
    let s = r.status().as_u16();
    (s, r.json().await.unwrap_or(Value::Null))
}

/// The live set as the editor sends it back (the same positions, cosmetics changed).
fn live_set(prizes: &[Value]) -> Vec<Value> {
    prizes
        .iter()
        .map(|p| json!({"depositTier": p["depositTier"], "positionFrom": p["positionFrom"], "positionTo": p["positionTo"], "name": p["name"], "prizeCostUsd": p["prizeCostUsd"], "costSource": p["costSource"], "image": p["image"], "mediaId": p["mediaId"], "icon": p["icon"], "active": p["active"], "sort": p["sort"]}))
        .collect()
}

#[tokio::test]
async fn the_open_windows_prize_set_cannot_change_but_its_cosmetics_can() {
    let Some(e) = env().await else { return };
    let body = e.get().await;
    let prizes = body["prizes"].as_array().unwrap().clone();
    assert_eq!(prizes.len(), 9);

    // a structural change on the live scope is refused with the reason the card shows
    let mut fewer = live_set(&prizes);
    fewer.pop();
    let (s, err) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/competition/prizes", "marketing").json(&json!({"scope": "live", "prizes": fewer, "reason": "x"})).send().await.unwrap()).await;
    assert_eq!(s, 422, "{err}");
    assert!(err["error"]["message"].as_str().unwrap_or("").contains("next window"), "{err}");

    // the same positions with a new name, a confirmed cost and one row switched off: allowed
    let mut set = live_set(&prizes);
    set[0]["name"] = json!("Royal Enfield Continental GT 650 (2026)");
    set[0]["prizeCostUsd"] = json!(5200.0);
    set[0]["costSource"] = Value::Null;
    set[8]["active"] = json!(false);
    let (s, after) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/competition/prizes", "marketing").json(&json!({"scope": "live", "prizes": set, "reason": "owner confirmed the landed cost"})).send().await.unwrap()).await;
    assert_eq!(s, 200, "{after}");
    let p0 = &after["prizes"][0];
    assert_eq!(p0["name"], "Royal Enfield Continental GT 650 (2026)");
    assert_eq!(p0["prizeCostUsd"], json!(5200.0));
    assert_eq!(p0["costSource"], "owner", "a cost the owner typed is the owner's");
    assert_eq!(after["prizes"][8]["active"], false);
    // an untouched seeded figure keeps its label
    assert_eq!(after["prizes"][1]["costSource"], "estimate");
    let rows = e.audit("competition.prizes").await;
    assert_eq!(rows.len(), 1);
    assert_eq!(rows[0].1.as_deref(), Some("owner confirmed the landed cost"));
    e.drop().await;
}

#[tokio::test]
async fn a_new_prize_set_belongs_to_the_next_window() {
    let Some(e) = env().await else { return };
    let before = e.get().await;
    assert_eq!(before["prizesNext"], json!([]));
    let next = json!([
        {"depositTier": 100, "positionFrom": 1, "positionTo": 1, "name": "Motorcycle", "prizeCostUsd": 4000, "icon": "bike"},
        {"depositTier": 100, "positionFrom": 2, "positionTo": 3, "name": "Weekend away", "prizeCostUsd": 800, "icon": "beach"},
        {"depositTier": 300, "positionFrom": 1, "positionTo": 1, "name": "Car", "prizeCostUsd": 18000, "icon": "car"}
    ]);
    let (s, after) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/competition/prizes", "marketing").json(&json!({"scope": "next", "prizes": next, "reason": "window 2 prizes"})).send().await.unwrap()).await;
    assert_eq!(s, 200, "{after}");
    assert_eq!(after["prizesNext"].as_array().unwrap().len(), 3);
    assert_eq!(after["prizesNext"][0]["windowFrom"], 2);
    assert_eq!(after["prizesNext"][0]["costSource"], "owner");
    // the open window still publishes its own set, untouched
    assert_eq!(after["prizes"].as_array().unwrap().len(), 9);
    assert_eq!(after["prizes"][0]["name"], "Royal Enfield Continental GT 650");
    // and the public payload shows the open window's prizes, never the pending ones
    let (_, pub_) = v(e.http.get(format!("{}/public/competition", e.base)).send().await.unwrap()).await;
    let names = pub_.to_string();
    assert!(names.contains("Royal Enfield"));
    assert!(!names.contains("Weekend away"), "a pending set is not published");
    e.drop().await;
}

#[tokio::test]
async fn the_next_windows_settings_are_validated_stored_and_audited() {
    let Some(e) = env().await else { return };
    for bad in [
        json!({"next": {"windowDays": 3}}),
        json!({"next": {"coverMultiple": 0.5}}),
        json!({"next": {"cashShare": 2}}),
        json!({"next": {"minQualifiedEntrants": 0}}),
        json!({"next": {"depositTiers": []}}),
        json!({"next": {"positionShares": {"1": 0.9, "2": 0.9}}}),
        json!({"next": {"whatever": 1}}),
    ] {
        let (s, body) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/competition/settings", "marketing").json(&bad).send().await.unwrap()).await;
        assert_eq!(s, 422, "{bad} -> {body}");
    }
    let good = json!({"reason": "window 2", "next": {"windowDays": 45, "minQualifiedEntrants": 25, "coverMultiple": 3.0, "cashShare": 0.2, "depositTiers": [200, 500, 2000], "positionShares": {"1": 0.5, "2": 0.3, "3": 0.2}}});
    let (s, after) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/competition/settings", "marketing").json(&good).send().await.unwrap()).await;
    assert_eq!(s, 200, "{after}");
    assert_eq!(after["settings"]["next"]["windowDays"], 45);
    assert_eq!(after["settings"]["next"]["depositTiers"], json!([200, 500, 2000]));
    // the open window keeps the terms it published
    assert_eq!(after["window"]["windowDays"], Value::Null, "the runner owns the live window block; settings never write into it");
    assert_eq!(e.audit("competition.settings").await.len(), 1);
    // a reader cannot write
    let (s, _) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/competition/settings", "viewer").json(&good).send().await.unwrap()).await;
    assert_eq!(s, 403);
    e.drop().await;
}

#[tokio::test]
async fn entrants_are_fed_by_the_runner_and_disqualified_by_the_owner() {
    let Some(e) = env().await else { return };
    let rows = json!({"n": 1, "entrants": [
        {"userId": 101, "pseudonym": "Trader #1", "depositTier": 100, "enteredAt": "2026-12-02T09:00:00Z", "firstDepositUsd": 120.0, "qualifyingLots": 12.5, "rawLots": 20.0, "qualifyingTrades": 7, "rank": 1, "state": "active", "feeRevenueUsd": 410.5},
        {"userId": 102, "pseudonym": "Trader #2", "depositTier": 100, "firstDepositUsd": 300.0, "qualifyingLots": 4.0, "rawLots": 6.0, "qualifyingTrades": 3, "rank": 2, "state": "equity_paused", "feeRevenueUsd": 90.0}
    ]});
    let (s, body) = v(e.internal(reqwest::Method::PUT, "/v1/growth/admin/competition/entrants").json(&rows).send().await.unwrap()).await;
    assert_eq!(s, 200, "{body}");
    assert_eq!(body["entrants"].as_array().unwrap().len(), 2);
    assert_eq!(body["entrants"][0]["pseudonym"], "Trader #1");
    assert_eq!(body["entrants"][1]["state"], "equity_paused");

    // only a published ground disqualifies
    let (s, err) = v(e.staff(reqwest::Method::POST, "/v1/growth/admin/competition/entrants/1/101/disqualify", "marketing").json(&json!({"reason": "because"})).send().await.unwrap()).await;
    assert_eq!(s, 422, "{err}");
    let (s, after) = v(e.staff(reqwest::Method::POST, "/v1/growth/admin/competition/entrants/1/101/disqualify", "marketing").json(&json!({"reason": "latency arbitrage", "note": "ticket 42"})).send().await.unwrap()).await;
    assert_eq!(s, 200, "{after}");
    let one = after["entrants"].as_array().unwrap().iter().find(|x| x["userId"] == 101).cloned().unwrap();
    assert_eq!(one["state"], "disqualified");
    assert_eq!(one["dqReason"], "latency arbitrage");
    assert!(one["dqBy"].as_str().unwrap().contains("staff:7"));
    assert_eq!(one["note"], "ticket 42");

    // the runner's next report never un-disqualifies
    let (_, body) = v(e.internal(reqwest::Method::PUT, "/v1/growth/admin/competition/entrants").json(&rows).send().await.unwrap()).await;
    let one = body["entrants"].as_array().unwrap().iter().find(|x| x["userId"] == 101).cloned().unwrap();
    assert_eq!(one["state"], "disqualified");
    assert_eq!(one["disqualified"], true);

    // reversible, and both moves are audited
    let (s, after) = v(e.staff(reqwest::Method::POST, "/v1/growth/admin/competition/entrants/1/101/reinstate", "marketing").json(&json!({"reason": "appeal upheld"})).send().await.unwrap()).await;
    assert_eq!(s, 200, "{after}");
    let one = after["entrants"].as_array().unwrap().iter().find(|x| x["userId"] == 101).cloned().unwrap();
    assert_eq!(one["state"], "active");
    assert!(one["dqReason"].is_null());
    assert_eq!(e.audit("competition.disqualify").await.len(), 1);
    assert_eq!(e.audit("competition.reinstate").await.len(), 1);

    // a note on its own
    let (s, after) = v(e.staff(reqwest::Method::POST, "/v1/growth/admin/competition/entrants/1/102/note", "marketing").json(&json!({"note": "called the client"})).send().await.unwrap()).await;
    assert_eq!(s, 200, "{after}");
    assert_eq!(after["entrants"].as_array().unwrap().iter().find(|x| x["userId"] == 102).unwrap()["note"], "called the client");

    // a reader sees the table and cannot change it
    let (s, read) = v(e.staff(reqwest::Method::GET, "/v1/growth/admin/competition", "viewer").send().await.unwrap()).await;
    assert_eq!(s, 200);
    assert_eq!(read["entrants"].as_array().unwrap().len(), 2);
    let (s, _) = v(e.staff(reqwest::Method::POST, "/v1/growth/admin/competition/entrants/1/102/note", "viewer").json(&json!({"note": "x"})).send().await.unwrap()).await;
    assert_eq!(s, 403);
    // the public payload never carries an entrant id
    let (_, pub_) = v(e.http.get(format!("{}/public/competition", e.base)).send().await.unwrap()).await;
    let text = pub_.to_string();
    for forbidden in ["101", "102", "userId", "entrants\":[{"] {
        assert!(!text.contains(forbidden), "public payload leaks {forbidden}");
    }
    e.drop().await;
}

#[tokio::test]
async fn fulfilment_moves_through_its_states_and_records_the_wallet_txn() {
    let Some(e) = env().await else { return };
    let (s, _) = v(e.internal(reqwest::Method::POST, "/v1/growth/admin/competition/winners")
        .json(&json!({"n": 1, "winners": [
            {"depositTier": 100, "position": 1, "userId": 55, "pseudonym": "Trader #7", "lots": 12.4, "prizeName": "Royal Enfield Continental GT 650", "awardKind": "prize"},
            {"depositTier": 300, "position": 1, "userId": 56, "pseudonym": "Trader #3", "lots": 8.0, "prizeName": "Mahindra Thar", "awardKind": "cash", "cashUsd": 61.5, "walletTxn": "wtx-9001", "replayed": true}
        ]}))
        .send().await.unwrap()).await;
    assert_eq!(s, 200);
    let body = e.get().await;
    let cash = body["winners"].as_array().unwrap().iter().find(|w| w["awardKind"] == "cash").cloned().unwrap();
    assert_eq!(cash["walletTxn"], "wtx-9001");
    assert_eq!(cash["replayed"], true);
    assert_eq!(cash["dispatchStatus"], "n/a");

    for (st_, tracking) in [("contacted", Value::Null), ("dispatched", json!("AWB-123")), ("delivered", Value::Null)] {
        let (s, after) = v(e.staff(reqwest::Method::POST, "/v1/growth/admin/competition/winners/1/100/1/fulfilment", "admin").json(&json!({"status": st_, "tracking": tracking, "note": "x"})).send().await.unwrap()).await;
        assert_eq!(s, 200, "{after}");
        let w = after["winners"].as_array().unwrap().iter().find(|w| w["awardKind"] == "prize").cloned().unwrap();
        assert_eq!(w["dispatchStatus"], st_);
        if st_ != "contacted" {
            assert_eq!(w["tracking"], "AWB-123", "the tracking number is kept once given");
        }
    }
    // a cash row has nothing to fulfil, and an unknown status is refused
    let (s, _) = v(e.staff(reqwest::Method::POST, "/v1/growth/admin/competition/winners/1/300/1/fulfilment", "admin").json(&json!({"status": "dispatched"})).send().await.unwrap()).await;
    assert_eq!(s, 422);
    let (s, _) = v(e.staff(reqwest::Method::POST, "/v1/growth/admin/competition/winners/1/100/1/fulfilment", "admin").json(&json!({"status": "lost"})).send().await.unwrap()).await;
    assert_eq!(s, 422);
    assert_eq!(e.audit("competition.fulfilment").await.len(), 3);
    // the runner reporting the same winners again keeps the fulfilment state
    let (_, _) = v(e.internal(reqwest::Method::POST, "/v1/growth/admin/competition/winners").json(&json!({"n": 1, "winners": [{"depositTier": 100, "position": 1, "userId": 55, "pseudonym": "Trader #7", "lots": 12.4, "prizeName": "Royal Enfield Continental GT 650", "awardKind": "prize"}]})).send().await.unwrap()).await;
    let body = e.get().await;
    assert_eq!(body["winners"][0]["dispatchStatus"], "delivered");
    e.drop().await;
}

#[tokio::test]
async fn a_prize_image_is_public_only_while_a_prize_carries_it() {
    let Some(e) = env().await else { return };
    // a 1x1 PNG, uploaded the way the Back Office uploads a prize image
    let png: Vec<u8> = vec![
        0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00, 0x00, 0x0D, 0x49, 0x48, 0x44, 0x52, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x08, 0x06, 0x00, 0x00, 0x00, 0x1F, 0x15, 0xC4,
        0x89, 0x00, 0x00, 0x00, 0x0A, 0x49, 0x44, 0x41, 0x54, 0x78, 0x9C, 0x63, 0x00, 0x01, 0x00, 0x00, 0x05, 0x00, 0x01, 0x0D, 0x0A, 0x2D, 0xB4, 0x00, 0x00, 0x00, 0x00, 0x49, 0x45, 0x4E, 0x44, 0xAE,
        0x42, 0x60, 0x82,
    ];
    let (s, body) = v(e.staff(reqwest::Method::POST, "/v1/growth/admin/media", "marketing").header("content-type", "image/png").body(png).send().await.unwrap()).await;
    assert_eq!(s, 200, "{body}");
    let id = body["media"]["id"].as_str().expect("the upload answers {media: {...}}").to_string();

    // nothing carries it yet: not public
    let r = e.http.get(format!("{}/public/competition/media/{id}", e.base)).send().await.unwrap();
    assert_eq!(r.status().as_u16(), 404);

    // the owner sets it on a live prize (cosmetic): now the page can show it, with no token
    let before = e.get().await;
    let mut set = live_set(before["prizes"].as_array().unwrap());
    set[0]["mediaId"] = json!(id);
    let (s, after) = v(e.staff(reqwest::Method::PUT, "/v1/growth/admin/competition/prizes", "marketing").json(&json!({"scope": "live", "prizes": set, "reason": "prize image"})).send().await.unwrap()).await;
    assert_eq!(s, 200, "{after}");
    assert_eq!(after["prizes"][0]["mediaId"], id.as_str());
    let r = e.http.get(format!("{}/public/competition/media/{id}", e.base)).send().await.unwrap();
    assert_eq!(r.status().as_u16(), 200);
    assert_eq!(r.headers().get("content-type").unwrap(), "image/png");

    // the public payload carries the reference, never the bytes or a cost
    let (_, pub_) = v(e.http.get(format!("{}/public/competition", e.base)).send().await.unwrap()).await;
    assert_eq!(pub_["tiers"][0]["prizes"][0]["image"], format!("media:{id}"));
    let text = pub_.to_string();
    for forbidden in ["prizeCost", "costSource", "4500"] {
        assert!(!text.contains(forbidden), "public payload leaks {forbidden}");
    }
    // an id nobody uses, and a malformed one, stay private
    for bad in ["0123456789abcdef01234567", "not-an-id"] {
        let r = e.http.get(format!("{}/public/competition/media/{bad}", e.base)).send().await.unwrap();
        assert_eq!(r.status().as_u16(), 404, "{bad}");
    }
    e.drop().await;
}

#[tokio::test]
async fn the_card_gets_a_rules_preview_of_the_open_and_the_next_window() {
    let Some(e) = env().await else { return };
    let md = format!("# Trading Competition — rules (window 1)\n\n{}\n\n---\n\nRules version `competition-rules-v1`.\n", "x".repeat(300));
    let (s, _) = v(e.internal(reqwest::Method::PUT, "/v1/growth/admin/competition/rules").json(&json!({"n": 1, "rulesMd": md, "rulesVersion": "competition-rules-v1", "configHash": "70bc8b4728c6", "termsVersion": "comp-terms-v1"})).send().await.unwrap()).await;
    assert_eq!(s, 200);
    let body = e.get().await;
    assert_eq!(body["rulesPreview"]["live"]["n"], 1);
    assert_eq!(body["rulesPreview"]["live"]["termsVersion"], "comp-terms-v1");
    assert!(body["rulesPreview"]["next"].is_null(), "no next text until the runner publishes it");
    let md2 = md.replace("window 1", "window 2");
    let (s, _) = v(e.internal(reqwest::Method::PUT, "/v1/growth/admin/competition/rules").json(&json!({"n": 2, "rulesMd": md2, "rulesVersion": "competition-rules-v1", "configHash": "70bc8b4728c6", "termsVersion": "comp-terms-9f0e1d2c3b4a"})).send().await.unwrap()).await;
    assert_eq!(s, 200);
    let body = e.get().await;
    assert_eq!(body["rulesPreview"]["next"]["n"], 2);
    assert_eq!(body["rulesPreview"]["next"]["termsVersion"], "comp-terms-9f0e1d2c3b4a", "an unlabelled wording is visible to the owner before the window opens");
    e.drop().await;
}
