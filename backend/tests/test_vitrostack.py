import os
import tempfile

# TEST_DATABASE_URL runs the suite against another database (e.g. an empty Postgres).
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or "sqlite:///" + os.path.join(tempfile.mkdtemp(), "t.db")
os.environ["VITRO_STORAGE"] = tempfile.mkdtemp()
os.environ.pop("GEMINI_API_KEY", None)

from fastapi.testclient import TestClient  # noqa: E402

from app.engines import cutting, glass, wind  # noqa: E402
from app.engines.schedule_parser import parse_file  # noqa: E402
from app.main import app  # noqa: E402
from contextlib import contextmanager  # noqa: E402


@contextmanager
def client(email="admin@vitrostack.local", password="admin123"):
    with TestClient(app) as c:
        r = c.post("/api/v1/auth/login", json={"email": email, "password": password})
        assert r.status_code == 200, r.text
        yield c


def test_wind_pressure_increases_with_height():
    low = wind.design_pressure("Mumbai", 10)["design_pressure_kpa"]
    high = wind.design_pressure("Mumbai", 100)["design_pressure_kpa"]
    assert 0.5 < low < high < 4


def test_unsafe_glass_gets_recommendation():
    r = wind.calculate_is875_wind_load("Mumbai", 42.9, 2400, 1500, "6mm_toughened")
    assert not r["safe"] and r["recommended_glass_spec"]
    ok = wind.calculate_is875_wind_load("Mumbai", 42.9, 2400, 1500, r["recommended_glass_spec"])
    assert ok["safe"]


def test_laminated_parse():
    s = glass.parse_glass_spec("13.52mm_laminated")
    assert s.plies_mm == [6, 6] and s.kind == "laminated"
    assert glass.parse_glass_spec("6+6 PVB laminated toughened").treatment == "toughened"


def test_cutting_no_overlap_and_within_sheet():
    res = cutting.optimize([{"tag": "A", "width_mm": 1200, "height_mm": 900, "quantity": 17},
                            {"tag": "B", "width_mm": 2000, "height_mm": 1100, "quantity": 5}])
    for g in res["groups"]:
        for s in g["sheets"]:
            ps = s["placements"]
            for p in ps:
                assert p["x"] + p["w"] <= s["width_mm"] and p["y"] + p["h"] <= s["height_mm"]
            for i, a in enumerate(ps):
                for b in ps[i + 1:]:
                    assert a["x"] + a["w"] <= b["x"] or b["x"] + b["w"] <= a["x"] or \
                        a["y"] + a["h"] <= b["y"] or b["y"] + b["h"] <= a["y"]
    assert res["totals"]["panel_count"] == 22


def test_offcuts_used_first():
    res = cutting.optimize([{"tag": "A", "width_mm": 1000, "height_mm": 800, "quantity": 1, "glass_spec": "s"}],
                           [{"id": 7, "width_mm": 1100, "height_mm": 900, "glass_spec": "s"}])
    assert res["totals"]["jumbo_sheets"] == 0 and res["totals"]["offcuts_used"] == 1


def test_sizes_with_one_piece_are_unavailable_to_optimizer():
    from app.db import Offcut
    from app.services import offcut_pieces, usable_offcuts

    def row(i, w, q, status="available"):
        return Offcut(id=i, glass_spec="s", width_mm=w, height_mm=900, rack="R", quantity=q, status=status)

    rows = [row(1, 1100, 1), row(2, 1500, 3), row(3, 2000, 0), row(4, 2500, 5, "reserved")]
    usable = usable_offcuts(rows)
    assert [o.id for o in usable] == [2]  # count 1 and 0 are unavailable; reserved stock is not available
    assert [p["id"] for p in offcut_pieces(usable)] == [2, 2, 2]  # one optimizer piece per stored unit


def test_schedule_parser_units():
    csv = b"Project X schedule\nTag,Width (m),Height (m),Qty,Floor\nW1,2.4,1.5,10,12\nW2,1.8,,4,12\n"
    r = parse_file("s.csv", csv)
    assert r["rows"][0]["width_mm"] == 2400 and r["rows"][0]["quantity"] == 10
    assert r["rows"][1]["needs_review"]


def test_agent_full_flow_and_approval():
    with client() as c:
        r = c.post("/api/v1/agent/chat", json={"message": "Quote 45 butt-joint windows of 2400x1500mm for a 12th-floor project in Mumbai"})
        assert r.status_code == 200, r.text
        m = r.json()["message"]
        tools = [s["tool"] for s in m["steps"]]
        assert tools.index("calculate_is875_wind_load") < tools.index("optimize_2d_glass_cutting")
        assert m["pending_action"]["tool"] == "generate_client_quote_pdf"
        sid, aid = r.json()["session_id"], m["pending_action"]["id"]
        r2 = c.post(f"/api/v1/agent/sessions/{sid}/actions/{aid}", json={"approve": True, "overrides": {"margin_percent": 20}})
        assert r2.status_code == 200, r2.text
        pid = r2.json()["project_id"]
        pdf = c.get(f"/api/v1/projects/{pid}/quote.pdf")
        assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"


def test_agent_asks_for_missing_inputs():
    with client() as c:
        m = c.post("/api/v1/agent/chat", json={"message": "quote 20 windows 1800x1200"}).json()["message"]
        assert "city" in m["content"] and not m.get("pending_action")


def test_whatsapp_breakage_creates_alert():
    with client() as c:
        r = c.post("/api/v1/whatsapp/simulate", json={"phone": "+919800000001", "text": "BROKEN W1-03"}).json()
        assert r["action"] == "breakage"
        assert c.post(f"/api/v1/alerts/{r['alert_id']}/approve").status_code == 200


def test_admin_prices_drive_quotes():
    with client() as c:
        base = c.get("/api/v1/admin/prices").json()
        assert base["prices"]["glass"]["8mm_toughened"] > 0
        m = c.post("/api/v1/agent/chat", json={"message": "Quote 10 windows 1200x900mm, 5th floor, Pune with 8mm toughened"}).json()["message"]
        pid = m["project_id"]
        before = c.get(f"/api/v1/projects/{pid}/quote-preview?margin_percent=18").json()["quote"]
        prices = base["prices"]
        prices["glass"]["8mm_toughened"] = base["prices"]["glass"]["8mm_toughened"] * 2
        prices["commercial"]["gst_pct"] = 12
        r = c.put("/api/v1/admin/prices", json={"prices": prices})
        assert r.status_code == 200, r.text
        after = c.get(f"/api/v1/projects/{pid}/quote-preview?margin_percent=18").json()["quote"]
        assert after["direct_cost"] > before["direct_cost"] and after["gst_percent"] == 12
        assert c.get("/api/v1/admin/prices/history").json()[0]["changed_by"] == "Admin"
        bad = {"glass": {"8mm_toughened": -5}}
        assert c.put("/api/v1/admin/prices", json={"prices": bad}).status_code == 400


def test_auth_required_and_roles():
    with TestClient(app) as anon:
        assert anon.get("/api/v1/projects").status_code == 401
        assert anon.get("/api/v1/health").status_code == 200
        assert anon.post("/api/v1/auth/login", json={"email": "admin@vitrostack.local", "password": "nope"}).status_code == 401
    with client("estimator@vitrostack.local", "estimator123") as est:
        assert est.get("/api/v1/projects").status_code == 200
        assert est.get("/api/v1/admin/prices").status_code == 403
        assert est.get("/api/v1/admin/users").status_code == 403
        assert est.get("/api/v1/auth/me").json()["user"]["role"] == "estimator"
        est.post("/api/v1/auth/logout")
        assert est.get("/api/v1/projects").status_code == 401


def test_admin_user_management():
    with client() as c:
        r = c.post("/api/v1/admin/users", json={"name": "Site Lead", "email": "lead@example.com", "role": "estimator"})
        assert r.status_code == 201, r.text
        temp, uid = r.json()["temporary_password"], r.json()["user"]["id"]
        me = c.get("/api/v1/auth/me").json()["user"]
        assert c.patch(f"/api/v1/admin/users/{me['id']}", json={"role": "estimator"}).status_code == 400
        assert c.patch(f"/api/v1/admin/users/{uid}", json={"active": False}).status_code == 200
    with TestClient(app) as c2:
        assert c2.post("/api/v1/auth/login", json={"email": "lead@example.com", "password": temp}).status_code == 401


def test_self_signup_is_gone():
    with TestClient(app) as c:
        r = c.post("/api/v1/auth/register", json={"name": "Asha", "email": "asha@glassworks.in", "password": "secret123"})
        assert r.status_code in (404, 405)
        assert c.get("/api/v1/auth/options").json()["allow_signup"] is False


def test_hierarchy_superadmin_company_admin_employees():
    with client("superadmin@vitrostack.local", "superadmin123") as su:
        assert su.get("/api/v1/projects").status_code == 403  # no company workspace of its own
        assert su.get("/api/v1/admin/users").status_code == 403
        r = su.post("/api/v1/platform/companies",
                    json={"name": "Glassworks Pvt Ltd", "admin_name": "Asha", "admin_email": "asha@glassworks.in"})
        assert r.status_code == 201, r.text
        cid, admin_pw = r.json()["company"]["id"], r.json()["temporary_password"]
        assert su.post("/api/v1/platform/companies",
                       json={"name": "glassworks pvt ltd", "admin_name": "X", "admin_email": "x@y.in"}).status_code == 400
        names = [c["name"] for c in su.get("/api/v1/platform/companies").json()]
        assert "VitroStack Demo" in names and "Glassworks Pvt Ltd" in names

    with client("asha@glassworks.in", admin_pw) as admin:
        me = admin.get("/api/v1/auth/me").json()["user"]
        assert me["role"] == "admin" and me["company_name"] == "Glassworks Pvt Ltd" and me["must_change_password"]
        assert admin.get("/api/v1/projects").json() == []  # isolated from the demo company
        assert admin.get("/api/v1/platform/companies").status_code == 403
        assert admin.post("/api/v1/admin/users", json={"name": "S", "email": "s@g.in", "role": "superadmin"}).status_code == 400
        r = admin.post("/api/v1/admin/users", json={"name": "Ravi", "email": "ravi@glassworks.in", "role": "architect"})
        assert r.status_code == 201, r.text
        arch_pw = r.json()["temporary_password"]
        pid = admin.post("/api/v1/projects", json={"name": "Tower", "city": "Pune", "building_height_m": 20,
                                                   "panels": [{"width_mm": 1000, "height_mm": 1000}]}).json()["id"]

    with client("ravi@glassworks.in", arch_pw) as arch:
        assert arch.get(f"/api/v1/projects/{pid}").json()["quote"] is None
        assert arch.get("/api/v1/projects").json()[0]["grand_total"] is None
        assert arch.post("/api/v1/projects", json={"name": "No", "city": "Pune", "building_height_m": 5,
                                                   "panels": [{"width_mm": 900, "height_mm": 900}]}).status_code == 403
        assert arch.post(f"/api/v1/projects/{pid}/validate").status_code == 403
        assert arch.post("/api/v1/agent/chat", json={"message": "hi"}).status_code == 403
        assert arch.post("/api/v1/offcuts", json={"width_mm": 500, "height_mm": 500}).status_code == 403
        assert arch.get("/api/v1/offcuts").status_code == 200
        assert arch.get("/api/v1/dashboard").json()["kpis"]["pipeline_value"] is None

    with client("superadmin@vitrostack.local", "superadmin123") as su:
        assert su.patch(f"/api/v1/platform/companies/{cid}", json={"status": "suspended"}).json()["status"] == "suspended"
    with TestClient(app) as c:
        r = c.post("/api/v1/auth/login", json={"email": "asha@glassworks.in", "password": admin_pw})
        assert r.status_code == 401 and "suspended" in r.json()["detail"]
    with client("superadmin@vitrostack.local", "superadmin123") as su:
        su.patch(f"/api/v1/platform/companies/{cid}", json={"status": "active"})
        admin_id = next(c for c in su.get("/api/v1/platform/companies").json() if c["id"] == cid)["admins"][0]["id"]
        new_pw = su.post(f"/api/v1/platform/admins/{admin_id}/reset-password").json()["temporary_password"]
    with client("asha@glassworks.in", new_pw):
        pass


def test_edit_and_delete_users():
    with client() as admin:
        uid_ = admin.post("/api/v1/admin/users", json={"name": "Temp", "email": "temp@demo.in", "role": "estimator"}).json()["user"]["id"]
        r = admin.patch(f"/api/v1/admin/users/{uid_}", json={"name": "Temp Two", "email": "Temp2@Demo.in", "role": "architect"})
        assert r.status_code == 200, r.text
        assert r.json()["user"]["email"] == "temp2@demo.in" and r.json()["user"]["role"] == "architect"
        assert admin.patch(f"/api/v1/admin/users/{uid_}", json={"email": "estimator@vitrostack.local"}).status_code == 400
        assert admin.patch(f"/api/v1/admin/users/{uid_}", json={"email": "not-an-email"}).status_code == 400
        assert admin.delete(f"/api/v1/admin/users/{uid_}").status_code == 204

    with client("superadmin@vitrostack.local", "superadmin123") as su:
        c = su.post("/api/v1/platform/companies", json={"name": "EditCo", "admin_name": "A1", "admin_email": "a1@editco.in"}).json()["company"]
        first = c["admins"][0]["id"]
        assert su.delete(f"/api/v1/platform/admins/{first}").status_code == 400  # only admin
        second = su.post(f"/api/v1/platform/companies/{c['id']}/admins", json={"name": "A2", "email": "a2@editco.in"}).json()["company"]
        a2 = next(a["id"] for a in second["admins"] if a["email"] == "a2@editco.in")
        r = su.patch(f"/api/v1/platform/admins/{a2}", json={"name": "A Two", "email": "a.two@editco.in"})
        assert r.status_code == 200 and any(a["email"] == "a.two@editco.in" and a["name"] == "A Two" for a in r.json()["admins"])
        assert su.patch(f"/api/v1/platform/companies/{c['id']}", json={"name": "EditCo Renamed"}).json()["name"] == "EditCo Renamed"
        r = su.delete(f"/api/v1/platform/admins/{first}")
        assert r.status_code == 200 and [a["id"] for a in r.json()["admins"]] == [a2]
        assert su.post(f"/api/v1/platform/admins/{a2}/password", json={"password": "short"}).status_code == 400
        r = su.post(f"/api/v1/platform/admins/{a2}/password", json={"password": "NewPass2024", "must_change": False})
        assert r.status_code == 200 and not r.json()["admins"][0]["must_change_password"]
    with client("a.two@editco.in", "NewPass2024") as a:
        assert a.get("/api/v1/auth/me").json()["user"]["must_change_password"] is False
        me_id = a.get("/api/v1/auth/me").json()["user"]["id"]
        assert a.post(f"/api/v1/admin/users/{me_id}/password", json={"password": "Another2024"}).status_code == 400
        e = a.post("/api/v1/admin/users", json={"name": "E", "email": "e@editco.in", "role": "estimator"}).json()["user"]["id"]
        assert a.post(f"/api/v1/admin/users/{e}/password", json={"password": "Estim8tor99"}).status_code == 200
    with client("e@editco.in", "Estim8tor99") as e_:
        assert e_.get("/api/v1/auth/me").json()["user"]["must_change_password"] is True


def test_estimator_can_work_but_not_admin():
    with client("estimator@vitrostack.local", "estimator123") as c:
        assert c.get("/api/v1/admin/users").status_code == 403
        assert c.post("/api/v1/offcuts", json={"width_mm": 500, "height_mm": 500}).status_code == 403
        assert c.delete("/api/v1/offcuts/1").status_code == 403
        r = c.post("/api/v1/projects", json={"name": "Est", "city": "Pune", "building_height_m": 10,
                                            "panels": [{"width_mm": 900, "height_mm": 900}]})
        assert r.status_code == 201, r.text


def test_window_designs_crud_and_scoping():
    design = {"name": "W01", "width_mm": 1800, "height_mm": 2100, "shape": "rect",
              "root": {"id": "a", "kind": "leaf", "open": "fixed", "fill": "glass"}}
    with client() as c:
        pid = c.post("/api/v1/projects", json={"name": "Designer test", "city": "Pune", "building_height_m": 20,
                                               "panels": [{"width_mm": 1000, "height_mm": 1000}]}).json()["id"]
        assert c.post("/api/v1/designs", json={"name": "Bad", "data": {"no": "root"}}).status_code == 400
        assert c.post("/api/v1/designs", json={"name": "Bad", "data": design, "project_id": "nope"}).status_code == 400
        r = c.post("/api/v1/designs", json={"name": "W01", "data": design, "project_id": pid, "summary": {"panes": 1}})
        assert r.status_code == 201, r.text
        did = r.json()["id"]
        assert r.json()["created_by"] == "Admin"
        listed = c.get(f"/api/v1/designs?project_id={pid}").json()
        assert [d["id"] for d in listed] == [did] and listed[0]["project_name"] == "Designer test"
        design["width_mm"] = 2400
        r = c.put(f"/api/v1/designs/{did}", json={"name": "W01 rev B", "data": design, "project_id": pid})
        assert r.json()["name"] == "W01 rev B" and r.json()["data"]["width_mm"] == 2400
        # Deleting the project keeps the design but unlinks it.
        assert c.delete(f"/api/v1/projects/{pid}").status_code == 204
        assert c.get(f"/api/v1/designs/{did}").json()["project_id"] is None
    with client("estimator@vitrostack.local", "estimator123") as c:
        assert c.get(f"/api/v1/designs/{did}").status_code == 200  # same organisation
        assert c.delete(f"/api/v1/designs/{did}").status_code == 204
        assert c.get(f"/api/v1/designs/{did}").status_code == 404


def test_only_admin_adds_offcuts():
    piece = {"glass_spec": "12mm_toughened", "width_mm": 900, "height_mm": 600}
    with client("estimator@vitrostack.local", "estimator123") as est:
        assert est.get("/api/v1/offcuts").status_code == 200
        assert est.post("/api/v1/offcuts", json=piece).status_code == 403
        pid = est.get("/api/v1/projects").json()[0]["id"]
        assert est.post(f"/api/v1/projects/{pid}/remnants").status_code == 403
    with client() as c:
        r = c.post("/api/v1/offcuts", json=piece)
        assert r.status_code == 201
        assert c.delete(f"/api/v1/offcuts/{r.json()['id']}").status_code == 204


def test_offcut_count_is_stored_on_one_row():
    piece = {"glass_spec": "12mm_toughened", "width_mm": 777, "height_mm": 555, "rack": "T-1", "quantity": 2}

    def rows(c):
        return [o for o in c.get("/api/v1/offcuts").json() if o["width_mm"] == 777 and o["rack"] == "T-1"]

    with client() as c:
        oid = c.post("/api/v1/offcuts", json=piece).json()["id"]
        again = c.post("/api/v1/offcuts", json={**piece, "quantity": 3}).json()
        assert again["id"] == oid and again["quantity"] == 5  # same size + rack adds to the same row
        assert len(rows(c)) == 1
        r = c.put(f"/api/v1/offcuts/{oid}/count", json={"count": 78}).json()
        assert r["quantity"] == 78 and r["usable"] is True and len(rows(c)) == 1
        r = c.put(f"/api/v1/offcuts/{oid}/count", json={"count": 1}).json()
        assert r["quantity"] == 1 and r["usable"] is False
        assert c.put(f"/api/v1/offcuts/{oid}/count", json={"count": -1}).status_code == 422
    with client("estimator@vitrostack.local", "estimator123") as est:
        assert est.put(f"/api/v1/offcuts/{oid}/count", json={"count": 3}).status_code == 403


def test_optimizer_reserves_part_of_a_row_and_releases_it():
    from app import services
    from app.db import Offcut, Panel, Project, SessionLocal

    with SessionLocal() as db:
        p = Project(name="Qty test", client="c", city="Mumbai", building_height_m=10, glass_spec="6mm_toughened",
                    glazing_system="x", wind={"all_safe": True})
        db.add(p)
        db.flush()
        db.add(Panel(project_id=p.id, tag="A", width_mm=1000, height_mm=800, quantity=2))
        row = Offcut(glass_spec="6mm_toughened", width_mm=1050, height_mm=850, rack="Q-1", quantity=5)
        db.add(row)
        db.commit()
        db.refresh(p)
        services.run_cutting(db, p)
        q = db.query(Offcut).filter(Offcut.width_mm == 1050, Offcut.rack == "Q-1")
        assert sorted((o.status, o.quantity) for o in q) == [("available", 3), ("reserved", 2)]
        services.release_offcuts(db, p.id)
        db.commit()
        assert [(o.status, o.quantity) for o in q] == [("available", 5)]  # merged back into one row


def _facade(joint, glass="12mm_toughened", op3="fixed"):
    return {"elevation_id": "W-101", "overall_width_mm": 4800, "overall_height_mm": 3000, "wind_pressure_kpa": 1.85,
            "bays": [{"bay_index": i, "x_mm": (i - 1) * 1600, "width_mm": 1600, "height_mm": 3000,
                      "operation": op3 if i == 3 else "fixed", "glass_spec": glass,
                      "track_system": "2_track_recessed" if op3 != "fixed" and i == 3 else None,
                      "right_joint": joint if i < 3 else None} for i in (1, 2, 3)]}


def test_facade_canvas_wind_bom_and_dxf():
    import io
    import math
    import ezdxf

    butt = {"type": "silicone_butt_joint", "gap_mm": 8, "sealant": "Dow_Dowsil_995"}
    with client("estimator@vitrostack.local", "estimator123") as c:
        # Unbacked butt joints leave the vertical edges free: 3 m panes spanning one way fail.
        free = c.post("/api/v1/canvas/validate-wind-load", json=_facade(butt)).json()
        assert not free["pass"] and all(p["support"].startswith("two-edge") for p in free["panes"])
        assert "glass fin" in free["panes"][0]["hint"]
        # A glass fin supports the edges, and 12 mm toughened passes at 1.85 kPa.
        fin = c.post("/api/v1/canvas/validate-wind-load", json=_facade({**butt, "backing": "glass_fin"})).json()
        assert fin["pass"] and all(p["support"] == "four-edge" for p in fin["panes"])
        j = fin["joints"][0]
        assert j["required_bite_mm"] == max(6, math.ceil(1.85 * j["short_span_mm"] / (2 * 138)))
        # Net glass: 1600 module − 50 frame − 4 (half gap) + 12 rebate into the frame; no rebate at the butt joint.
        assert (fin["panes"][0]["glass_width_mm"], fin["panes"][0]["glass_height_mm"]) == (1558, 2924)

        # Site wind pressure is computed with IS 875 when a site is given.
        site = c.post("/api/v1/canvas/validate-wind-load", json={**_facade(butt), "site": {"city": "Mumbai", "height_m": 45}}).json()
        assert site["wind"]["city"] == "Mumbai" and site["wind_pressure_kpa"] == site["wind"]["design_pressure_kpa"]

        # BOM: 2 butt joints × 2.9 m, silicone = 8 × 12 × 2900 mm³ each, polished edges on both sides of each joint.
        bom = c.post("/api/v1/canvas/extract-bom", json=_facade({**butt, "backing": "glass_fin"})).json()
        assert bom["silicone"]["butt_joint_m"] == 5.8 and bom["silicone"]["net_ml"] == round(2 * 8 * 12 * 2900 / 1000)
        assert bom["polished_edge_m"] == round(4 * 2924 / 1000, 2) and bom["aluminium"]["mullion_m"] == 0
        # Sliding bay with mullions: track head + sill, and a slider beside a butt joint is an error.
        slide = c.post("/api/v1/canvas/extract-bom", json=_facade({"type": "aluminum_mullion"}, op3="sliding_left")).json()
        assert slide["aluminium"]["tracks"][0]["length_m"] == round(2 * (1600 - 25 - 50) / 1000, 2)
        bad = c.post("/api/v1/canvas/validate-wind-load", json=_facade(butt, op3="sliding_left")).json()
        assert any(i["level"] == "error" and "sliding" in i["message"] for i in bad["issues"])
        # DGU is cut as two 6 mm lites.
        dgu = c.post("/api/v1/canvas/extract-bom", json=_facade({"type": "aluminum_mullion"}, glass="24mm_dgu")).json()
        assert {x["glass_spec"] for x in dgu["cutting_list"]} == {"6mm_toughened"} and sum(x["quantity"] for x in dgu["cutting_list"]) == 6

        # Geometry that doesn't add up is rejected.
        wrong = _facade(butt)
        wrong["bays"][0]["width_mm"] = 1500
        r = c.post("/api/v1/canvas/validate-wind-load", json=wrong)
        assert r.status_code == 400 and "4700" in r.json()["detail"]

        # DXF is a readable drawing in millimetres with the expected layers.
        r = c.post("/api/v1/canvas/export-dxf", json=_facade(butt))
        assert r.status_code == 200 and r.headers["content-disposition"].endswith('"W-101.dxf"')
        doc = ezdxf.read(io.StringIO(r.content.decode()))
        assert doc.header["$INSUNITS"] == 4
        layers = {e.dxf.layer for e in doc.modelspace()}
        assert {"VS-FRAME", "VS-GLASS", "VS-BUTT-JOINT", "VS-DIMENSIONS"} <= layers

        # Facade elevations save to the shared library but stay out of the window designer's list.
        saved = c.post("/api/v1/designs", json={"name": "Lobby", "data": {"kind": "facade", "bays": [{}]}})
        assert saved.status_code == 201
        assert all(d["id"] != saved.json()["id"] for d in c.get("/api/v1/designs").json())
        assert any(d["id"] == saved.json()["id"] for d in c.get("/api/v1/designs?kind=facade").json())
        assert c.post("/api/v1/designs", json={"name": "x", "data": {"kind": "facade", "bays": []}}).status_code == 400
        c.delete(f"/api/v1/designs/{saved.json()['id']}")


def test_facade_infills_and_doors():
    mull = {"type": "aluminum_mullion"}
    data = _facade(mull)
    data["bays"][0] = {**data["bays"][0], "operation": None, "glass_spec": None, "panes": [
        {"pane_index": 1, "height_mm": 600, "infill": "louvre"},
        {"pane_index": 2, "height_mm": 2400, "operation": "door"}]}
    data["bays"][1] = {**data["bays"][1], "operation": "tilt_turn", "infill": "glass"}
    data["bays"][2] = {**data["bays"][2], "infill": "spandrel"}
    with client("estimator@vitrostack.local", "estimator123") as c:
        v = c.post("/api/v1/canvas/validate-wind-load", json=data).json()
        assert not [i for i in v["issues"] if i["level"] == "error"], v["issues"]
        by = {p["mark"]: p for p in v["panes"]}
        assert by["W-101/B1-A"]["infill"] == "louvre" and by["W-101/B1-A"]["utilisation"] == 0
        assert by["W-101/B1-B"]["support"] == "four-edge"
        b = c.post("/api/v1/canvas/extract-bom", json=data).json()
        assert sorted(x["infill"] for x in b["infill_panels"]) == ["louvre", "spandrel"]
        assert {g["mark"] for g in b["glass"]} == {"W-101/B1-B", "W-101/B2-A"}
        assert b["aluminium"]["sash_m"] > 0
        # A door above a transom, an opening louvre and a spandrel at a butt joint are errors.
        bad = _facade({"type": "silicone_butt_joint", "gap_mm": 8, "backing": "glass_fin"})
        bad["bays"][0] = {**bad["bays"][0], "operation": None, "panes": [
            {"pane_index": 1, "height_mm": 2400, "operation": "door"}, {"pane_index": 2, "height_mm": 600}]}
        bad["bays"][1] = {**bad["bays"][1], "infill": "spandrel"}
        bad["bays"][2] = {**bad["bays"][2], "operation": "casement", "infill": "louvre"}
        msgs = " ".join(i["message"] for i in c.post("/api/v1/canvas/validate-wind-load", json=bad).json()["issues"])
        assert "bottom pane" in msgs and "can't be silicone butt-jointed" in msgs and "can't open" in msgs
        assert c.post("/api/v1/canvas/export-dxf", json=data).status_code == 200


def test_demo_accounts_are_restored_at_startup():
    from app import auth as A
    from app.db import SessionLocal, User
    from sqlalchemy import select
    with SessionLocal() as db:  # simulate an older database: a missing and a changed demo account
        db.delete(db.scalar(select(User).where(User.email == "architect@vitrostack.local")))
        est = db.scalar(select(User).where(User.email == "estimator@vitrostack.local"))
        est.password_hash, est.must_change_password = A.hash_password("Somethingelse1"), True
        db.commit()
    A.seed_users()
    for email, pw in (("architect@vitrostack.local", "architect123"), ("estimator@vitrostack.local", "estimator123")):
        with client(email, pw) as c:
            me = c.get("/api/v1/auth/me").json()["user"]
            assert me["email"] == email and not me["must_change_password"]


# ---------------------------------------------------------------- public landing page

def _lead_form(**over):
    data = {"full_name": "Asha Rao", "company": "Rao Architects", "role": "architect", "phone": "9876543210",
            "city": "Mumbai", "notes": "Tower B"}
    data.update(over)
    return data


def test_quick_spec_matches_engine():
    with TestClient(app) as c:
        r = c.post("/api/v1/public/quick-spec", json={"city": "mumbai", "floor": 30, "width_mm": 1500, "height_mm": 2400, "zone": "corner"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["height_m"] == 99.0
        assert d["design_pressure_kpa"] == wind.design_pressure("Mumbai", 99.0, 3, "corner")["design_pressure_kpa"]
        assert d["min_safe_toughened"]["glass_spec"] == "10mm_toughened" and d["compliant"]
        assert c.post("/api/v1/public/quick-spec", json={"city": "Atlantis", "floor": 3, "width_mm": 1000, "height_mm": 1000}).status_code == 422
        assert c.post("/api/v1/public/quick-spec", json={"city": "Pune", "floor": 3, "width_mm": 50, "height_mm": 1000}).status_code == 422


def test_public_lead_with_schedule_creates_draft_project():
    csv = b"Window Tag,Width,Height,Qty\nW1,1500,2400,4\nW2,1200,1800,2\n"
    with TestClient(app) as c:
        r = c.post("/api/v1/public/leads", headers={"x-forwarded-for": "10.0.0.1"},
                   data=_lead_form(spec_height_m="39.6", spec_zone="corner", spec_glass="10mm_toughened"),
                   files=[("files", ("schedule.csv", csv, "text/csv"))])
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["reference"].startswith("TNF-") and body["project_draft"] is True

    with client() as c:
        leads = c.get("/api/v1/leads").json()
        lead = next(x for x in leads if x["reference"] == body["reference"])
        assert lead["phone"] == "+919876543210" and lead["files"][0]["rows"] == 2
        p = c.get(f"/api/v1/projects/{lead['project_id']}").json()
        assert p["building_height_m"] == 39.6 and p["zone"] == "corner" and len(p["panels"]) == 2
        r = c.patch(f"/api/v1/leads/{lead['id']}", json={"status": "contacted"})
        assert r.status_code == 200 and r.json()["status"] == "contacted"


def test_public_lead_validation_honeypot_and_auth():
    with TestClient(app) as c:
        h = {"x-forwarded-for": "10.0.0.2"}
        r = c.post("/api/v1/public/leads", headers=h, data=_lead_form(phone="12345", role="ceo"))
        assert r.status_code == 422 and set(r.json()["detail"]["fields"]) == {"phone", "role"}
        r = c.post("/api/v1/public/leads", headers=h, data=_lead_form(), files=[("files", ("x.docx", b"x", "application/octet-stream"))])
        assert r.status_code == 422
        r = c.post("/api/v1/public/leads", headers=h, data=_lead_form(website="http://spam"))
        assert r.status_code == 201
        assert c.get("/api/v1/leads").status_code == 401  # staff list needs sign-in
    with client() as c:
        assert all(x["company"] != "Rao Architects" or x["notes"] == "Tower B" for x in c.get("/api/v1/leads").json())
        refs = [x["reference"] for x in c.get("/api/v1/leads").json()]
        assert r.json()["reference"] not in refs  # honeypot submission was not stored


def test_public_lead_rate_limited():
    with TestClient(app) as c:
        h = {"x-forwarded-for": "10.0.0.3"}
        codes = [c.post("/api/v1/public/leads", headers=h, data=_lead_form()).status_code for _ in range(6)]
        assert codes[:5] == [201] * 5 and codes[5] == 429


def test_schedule_mm_to_ft_area_of_work():
    from app.engines import schedule_parser
    csv_text = ("Wing A,,,,\n,Width (mm,Height(mm,Nos,Area of work\n"
                "SW1,2350,1900,60,\nV,600,1000,90,\n,,,,12402.85\n")
    r = schedule_parser.parse_file("wing.csv", csv_text.encode())
    assert [x["window_tag"] for x in r["rows"]] == ["SW1", "V"]  # unlabelled tag column kept, total row skipped
    sw1 = r["rows"][0]
    assert (sw1["width_ft"], sw1["height_ft"], sw1["area_sqft"]) == (7.71, 6.23, 48.06)
    assert sw1["area_of_work_sqft"] == 2883.65
    assert r["total_area_of_work_sqft"] == round(2883.65 + 581.25, 2)
    ft = schedule_parser.parse_file("ft.csv", b"Tag,Width (ft),Height (ft),Qty\nA,10,5,1\n")["rows"][0]
    assert (ft["width_mm"], ft["height_mm"]) == (3048, 1524)


def test_sliding_design_2_3_4_shutters():
    from app.engines import sliding
    d2 = sliding.design_window(2350, 1900, 2, "10mm_toughened", 1.5, quantity=60)
    assert d2["shutters"] == 2 and d2["tracks"] == 2
    assert d2["shutter_width_mm"] == round((2350 - 50 + 30) / 2) and d2["glass_pieces"] == 120
    d3 = sliding.design_window(3000, 1300, 3, "10mm_toughened", 1.5)
    assert d3["tracks"] == 3 and d3["shutter_width_mm"] == round((3000 - 50 + 60) / 3)
    d4 = sliding.design_window(3000, 1300, 4, "10mm_toughened", 1.5)
    assert d4["tracks"] == 2 and [s["track"] for s in d4["items"]] == [0, 1, 1, 0]
    assert d4["shutter_width_mm"] == round((3000 - 50 + 60) / 4)  # centre meeting stile has no overlap
    assert sliding.design_window(2350, 1900, None, "10mm_toughened", 1.5)["shutters"] == 2  # suggested
    assert sliding.suggest_shutters(3000) == 3 and sliding.suggest_shutters(4500) == 4
    assert sliding.design_window(600, 1000, 4, "10mm_toughened", 1.5)["warnings"]
