"""Decision support: explainable scores, board allocation without double-booking, path advice, donor offers."""
from bcapp import dss
from bcapp import models as m
from bcapp.extensions import db

from .test_flow import act, app, login, req, user  # noqa: F401


def test_coverage_understands_ranges_and_lists():
    assert dss.covers_purok("Puroks 1-10", 7)
    assert not dss.covers_purok("Puroks 1-10", 12)
    assert dss.covers_purok("Purok 3, 7, 12", 12)
    assert dss.covers_purok("All puroks", 21)


def test_explanation_adds_up_and_counts_promised_stock(app):
    r3 = m.AssistanceRequest.query.filter_by(status=m.ST_MATCHING).one()
    listing = m.Resource.query.filter_by(name="School supply set (grade school)").one()
    e = dss.explain(r3, listing)
    assert e["score"] == sum(p[1] for p in e["parts"]) and e["parts"][0][1] == dss.W_FIT  # full item fit
    # Units promised to another open match are not free.
    other = m.AssistanceRequest(ref="REQ-X", resident_id=r3.resident_id, category="education", item_name="x",
                                quantity=1, urgency="soon", explanation="x", purok=1)
    db.session.add(other)
    db.session.flush()
    db.session.add(m.Match(request_id=other.id, provider_id=listing.provider_id, resource_id=listing.id,
                           quantity=49, status="proposed"))
    db.session.commit()
    e = dss.explain(r3, listing)
    assert e["free"] == 1 and e["give"] == 1 and not e["qty_ok"]


def test_board_gives_scarce_stock_to_higher_priority_first(app):
    p1 = user(m.PROVIDER, 0)
    wheel = m.Resource.query.filter_by(provider_id=p1.id, name="Wheelchair, standard").one()
    wheel.quantity_available = 1
    residents = m.User.query.filter_by(role=m.RESIDENT).all()
    made = []
    for i, (score, who) in enumerate([(40, residents[0]), (85, residents[1])]):
        r = m.AssistanceRequest(ref=f"REQ-W{i}", resident_id=who.id, category="health", item_name="Wheelchair",
                                quantity=1, urgency="urgent", explanation="x", purok=who.purok or 1,
                                status=m.ST_MATCHING, score_total=score, decision="approved",
                                fulfillment_path=m.PATH_PROVIDER)
        db.session.add(r)
        made.append(r)
    db.session.commit()
    rows = {row["req"].ref: row for row in dss.matching_board()}
    assert rows["REQ-W1"]["pick"]["resource"].id == wheel.id  # score 85 wins the only wheelchair
    low = rows["REQ-W0"]["pick"]
    assert low is None or low["resource"].id != wheel.id

    # The secretary sends the board's pairings in one go.
    sc = login(app, user(m.SECRETARY))
    sc.post("/matching/propose", data={"pair": [f"{made[1].id}:{wheel.id}"]})
    assert req("REQ-W1").status == m.ST_MATCH_PROPOSED
    assert req("REQ-W1").active_match.quantity == 1
    assert sc.get("/matching/").status_code == 200
    assert login(app, user(m.CAPTAIN)).get("/matching/").status_code == 200
    assert login(app, user(m.KAGAWAD)).get("/matching/").status_code == 403


def test_path_advice_for_the_captain(app):
    r2 = m.AssistanceRequest.query.filter_by(status=m.ST_DECISION).one()  # 2 family food packs
    advice = dss.recommend_path(r2)
    assert advice["path"] == m.PATH_BARANGAY and "Family food pack" in advice["reasons"][0]
    page = login(app, user(m.CAPTAIN)).get(f"/requests/{r2.ref}").data.decode()
    assert "Suggested: barangay stock" in page


def test_donor_offer_confirmed_by_secretary(app):
    r3 = m.AssistanceRequest.query.filter_by(status=m.ST_MATCHING).one()
    p2 = user(m.PROVIDER, 1)
    pc = login(app, p2)
    page = pc.get("/resources/needs").data.decode()
    assert "School supply set" in page and "Liza Mendoza" not in page  # anonymous
    listing = m.Resource.query.filter_by(provider_id=p2.id, name="School supply set (grade school)").one()
    pc.post(f"/resources/needs/{r3.id}/offer", data={"resource_id": listing.id, "quantity": 2})
    offer = m.Match.query.filter_by(request_id=r3.id, status="offered").one()
    assert offer.origin == "donor" and req(r3.ref).status == m.ST_MATCHING
    # A second offer from the same donor is refused.
    pc.post(f"/resources/needs/{r3.id}/offer", data={"resource_id": listing.id, "quantity": 2})
    assert m.Match.query.filter_by(request_id=r3.id).count() == 1
    assert "Liza Mendoza" not in pc.get(f"/resources/matches/{offer.id}").data.decode()

    sc = login(app, user(m.SECRETARY))
    assert "Donor offers" in sc.get(f"/requests/{r3.ref}").data.decode()
    act(sc, r3.ref, "confirm_offer", match_id=offer.id)
    assert req(r3.ref).status == m.ST_MATCH_ACCEPTED
    assert "Liza Mendoza" in pc.get(f"/resources/matches/{offer.id}").data.decode()
    titles = [n.title for n in m.Notification.query.filter_by(user_id=r3.resident_id)]
    assert "A donor will provide your items" in titles


def test_offers_only_on_approved_requests(app):
    r1 = m.AssistanceRequest.query.filter_by(status=m.ST_SUBMITTED).one()  # wheelchair, not yet reviewed
    p1 = user(m.PROVIDER, 0)
    wheel = m.Resource.query.filter_by(provider_id=p1.id, name="Wheelchair, standard").one()
    pc = login(app, p1)
    assert "Wheelchair" not in pc.get("/resources/needs").data.decode()
    pc.post(f"/resources/needs/{r1.id}/offer", data={"resource_id": wheel.id, "quantity": 1})
    assert m.Match.query.filter_by(request_id=r1.id).count() == 0
