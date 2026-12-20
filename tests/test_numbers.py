from __future__ import annotations

from core.numbers import NumberedControls
from core.router import RequestRouter
from drivers.base import UiaControl
from tests.fakes import FakeDriver


def test_numbers_cap_ttl_and_consume_before_review():
    now = [0.0]
    nc = NumberedControls(ttl_s=20.0, max_items=48, clock=lambda: now[0])
    controls = [
        UiaControl(control_id=f"id{i}", role="button", name=f"Btn {i}", x=10, y=10, w=50, h=20)
        for i in range(60)
    ]

    entries = nc.show(controls)
    assert len(entries) == 48
    assert entries[0].number == 1
    assert entries[-1].number == 48

    # Consuming 2 immediately clears the entire list so replay fails
    target = nc.consume_for_review(2)
    assert target is not None and target.name == "Btn 1"
    assert nc.is_active() is False
    assert nc.consume_for_review(2) is None

    # TTL expiry clears list
    nc.show(controls[:3])
    now[0] = 25.0
    assert nc.current() == []


def test_router_order_numbers_local_point_ai():
    driver = FakeDriver(
        controls=[
            UiaControl(control_id="abc", role="button", name="Save", x=100, y=200, w=80, h=30),
            UiaControl(control_id="def", role="button", name="Delete", x=220, y=200, w=80, h=30),
        ]
    )
    router = RequestRouter()

    r_show = router.route("show numbers", driver=driver)
    assert r_show.route == "numbers" and len(r_show.numbered_entries) == 2

    r_click = router.route("click 2", driver=driver)
    assert r_click.route == "numbers"
    assert r_click.requires_mandatory_approval is True
    assert r_click.target_control is not None and r_click.target_control.name == "Delete"
    # List was consumed before review
    assert router.numbers.is_active() is False

    r_scroll = router.route("scroll down", driver=driver)
    assert r_scroll.route == "local_command" and not r_scroll.used_ai

    r_point = router.route("point to Save", driver=driver)
    assert r_point.route == "point" and not r_point.used_ai

    r_ai = router.route("summarize the open document", driver=driver)
    assert r_ai.route == "ai" and r_ai.used_ai is True
