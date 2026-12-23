"""Factory Reservation scopes: which work conflicts, which factory a state database belongs to (ADR 0188)."""

import pytest

from sandbox.deployments._kinds import DEPLOY_KINDS
from sandbox.factory_reservations import DEPLOY_KIND_SCOPES, SCOPES, covers, deploy_kind_scope, scope_for_factory_db
from sandbox.factory_reservations._scopes import checked_scope


def test_live_and_staging_reservations_coexist_but_host_conflicts_with_both():
    assert "staging" not in SCOPES["live"].conflicts
    assert "live" not in SCOPES["staging"].conflicts
    assert {"live", "staging"} <= SCOPES["host"].conflicts


@pytest.mark.parametrize("first", sorted(SCOPES))
@pytest.mark.parametrize("second", sorted(SCOPES))
def test_conflicts_are_symmetric_and_every_scope_blocks_itself(first, second):
    assert (second in SCOPES[first].conflicts) == (first in SCOPES[second].conflicts)
    assert (first in SCOPES[first].conflicts) is True


@pytest.mark.parametrize(
    ("held", "needed", "expected"),
    [
        ("live", "live", True),
        ("staging", "staging", True),
        ("live", "staging", False),
        ("staging", "live", False),
        ("host", "live", True),
        ("host", "staging", True),
        ("host", "host", True),
        ("live", "host", False),
    ],
)
def test_a_held_scope_covers_only_its_own_factory_or_host_work(held, needed, expected):
    assert covers(held, needed) is expected


def test_every_deploy_kind_declares_the_scope_it_changes():
    assert set(DEPLOY_KIND_SCOPES) == {kind.name for kind in DEPLOY_KINDS}
    assert deploy_kind_scope("dashboard") == "live"
    assert deploy_kind_scope("resources") == "host"
    assert deploy_kind_scope("docs") is None
    assert deploy_kind_scope("staging") == "staging"


def test_an_unknown_deploy_kind_is_rejected():
    with pytest.raises(ValueError, match="Unknown deployment kind"):
        deploy_kind_scope("nonexistent")


def test_an_unknown_scope_is_rejected_with_the_valid_choices():
    with pytest.raises(ValueError, match="choose from host, live, staging"):
        checked_scope("production")


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/opt/sandbox-dashboard/.data/factory.db", "live"),
        ("/opt/factory-staging/.data/factory.db", "staging"),
        # The Production Factory's cutover path maps to live before the old directory is retired (issue #765).
        ("/opt/factory-production/.data/factory.db", "live"),
        # The Preview Factory's data directory (issue #765, decision 9) is staging.
        ("/opt/factory-preview/.data/factory.db", "staging"),
        ("/opt/factory-preview/.data/../../sandbox-dashboard/.data/factory.db", "live"),
        ("/opt/factory-preview-backup/.data/factory.db", None),
        # Normalization must not let a path escape its factory's directory.
        ("/opt/factory-staging/.data/../../sandbox-dashboard/.data/factory.db", "live"),
        ("/opt/factory-staging/../other/factory.db", None),
        # A sibling directory sharing the prefix is a different factory's path, not staging.
        ("/opt/factory-staging-backup/.data/factory.db", None),
        ("/root/.modal/factory.db", None),
        ("./factory.db", None),
    ],
)
def test_a_state_database_maps_to_the_factory_it_belongs_to(path, expected):
    assert scope_for_factory_db(path) == expected
