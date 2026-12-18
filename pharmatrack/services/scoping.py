from sqlalchemy import and_, func, or_

from pharmatrack.models import Alert, Medicine, User


def medical_store_visibility_clause(user: User):
    """
    Scope medical_store records to users sharing the same normalized organization_name.
    Staff without an organization_name share the unassigned store scope only.
    """
    org = (user.organization_name or "").strip().lower()
    if org:
        return and_(
            Medicine.inventory_scope == Medicine.SCOPE_MEDICAL_STORE,
            Medicine.owner.has(func.lower(func.trim(User.organization_name)) == org),
        )
    return and_(
        Medicine.inventory_scope == Medicine.SCOPE_MEDICAL_STORE,
        Medicine.owner.has(or_(User.organization_name.is_(None), func.trim(User.organization_name) == "")),
    )


def scoped_medicines_query(user: User):
    if user.role == User.ROLE_ADMIN:
        return Medicine.query
    if user.role in (User.ROLE_SHOP_OWNER, User.ROLE_PHARMACIST):
        return Medicine.query.filter(
            or_(
                medical_store_visibility_clause(user),
                Medicine.user_id == user.id,
            )
        )
    return Medicine.query.filter_by(user_id=user.id)


def scoped_alerts_query(user: User):
    if user.role == User.ROLE_ADMIN:
        return Alert.query
    if user.role in (User.ROLE_SHOP_OWNER, User.ROLE_PHARMACIST):
        return Alert.query.join(Medicine).filter(
            or_(
                medical_store_visibility_clause(user),
                Medicine.user_id == user.id,
            )
        )
    return Alert.query.filter_by(user_id=user.id)
