import pytest

from pharmatrack import create_app
from pharmatrack.extensions import db
from pharmatrack.models import User


@pytest.fixture
def app():
    application = create_app("testing")
    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def users(app):
    household = User(
        full_name="Test Household",
        email="household@test.local",
        role=User.ROLE_HOUSEHOLD,
        warning_days=4,
    )
    household.set_password("Secret123")

    other_household = User(
        full_name="Other Household",
        email="other@test.local",
        role=User.ROLE_HOUSEHOLD,
        warning_days=4,
    )
    other_household.set_password("Secret123")

    shop_owner = User(
        full_name="Test Shop Owner",
        email="shop@test.local",
        role=User.ROLE_SHOP_OWNER,
        warning_days=4,
    )
    shop_owner.set_password("Secret123")

    pharmacist = User(
        full_name="Test Pharmacist",
        email="pharma@test.local",
        role=User.ROLE_PHARMACIST,
        warning_days=4,
    )
    pharmacist.set_password("Secret123")

    admin = User(
        full_name="Test Admin",
        email="admin@test.local",
        role=User.ROLE_ADMIN,
        warning_days=4,
    )
    admin.set_password("Admin123")

    db.session.add_all([household, other_household, shop_owner, pharmacist, admin])
    db.session.commit()
    return {
        "household": household,
        "other_household": other_household,
        "shop_owner": shop_owner,
        "pharmacist": pharmacist,
        "admin": admin,
    }
