from datetime import date
from typing import Final

from pydantic import BaseModel

from app.tools.models import ContractState, Tier


class DemoCustomer(BaseModel):
    customer_id: str
    email: str
    verification_token: str
    tier: Tier
    contract_status: ContractState
    renewal_date: date
    term: str
    seats: int
    cancellation_window_days: int


DEMO_CUSTOMERS: Final[tuple[DemoCustomer, ...]] = (
    DemoCustomer(
        customer_id="cus_free_active",
        email="freya.free@example.test",
        verification_token="111111",
        tier=Tier.FREE,
        contract_status=ContractState.ACTIVE,
        renewal_date=date(2026, 12, 15),
        term="monthly",
        seats=1,
        cancellation_window_days=1,
    ),
    DemoCustomer(
        customer_id="cus_free_trial",
        email="taylor.trial@example.test",
        verification_token="222222",
        tier=Tier.FREE,
        contract_status=ContractState.TRIAL,
        renewal_date=date(2026, 12, 7),
        term="monthly",
        seats=1,
        cancellation_window_days=1,
    ),
    DemoCustomer(
        customer_id="cus_pro_active",
        email="priya.pro@example.test",
        verification_token="333333",
        tier=Tier.PRO,
        contract_status=ContractState.ACTIVE,
        renewal_date=date(2027, 3, 1),
        term="annual",
        seats=12,
        cancellation_window_days=30,
    ),
    DemoCustomer(
        customer_id="cus_pro_expiring",
        email="evan.expiring@example.test",
        verification_token="444444",
        tier=Tier.PRO,
        contract_status=ContractState.EXPIRING_SOON,
        renewal_date=date(2026, 12, 10),
        term="annual",
        seats=8,
        cancellation_window_days=30,
    ),
    DemoCustomer(
        customer_id="cus_pro_dispute",
        email="dina.dispute@example.test",
        verification_token="555555",
        tier=Tier.PRO,
        contract_status=ContractState.IN_DISPUTE,
        renewal_date=date(2027, 1, 20),
        term="monthly",
        seats=4,
        cancellation_window_days=7,
    ),
    DemoCustomer(
        customer_id="cus_ent_active",
        email="elena.enterprise@example.test",
        verification_token="666666",
        tier=Tier.ENTERPRISE,
        contract_status=ContractState.ACTIVE,
        renewal_date=date(2027, 8, 1),
        term="annual",
        seats=250,
        cancellation_window_days=90,
    ),
    DemoCustomer(
        customer_id="cus_ent_expired",
        email="xavier.expired@example.test",
        verification_token="777777",
        tier=Tier.ENTERPRISE,
        contract_status=ContractState.EXPIRED,
        renewal_date=date(2026, 8, 1),
        term="annual",
        seats=100,
        cancellation_window_days=90,
    ),
    DemoCustomer(
        customer_id="cus_ent_cancelled",
        email="casey.cancelled@example.test",
        verification_token="888888",
        tier=Tier.ENTERPRISE,
        contract_status=ContractState.CANCELLED,
        renewal_date=date(2026, 10, 1),
        term="annual",
        seats=75,
        cancellation_window_days=90,
    ),
)


def find_customer(identity: str) -> DemoCustomer | None:
    normalized = identity.casefold().strip()
    return next((item for item in DEMO_CUSTOMERS if normalized in {item.email.casefold(), item.customer_id.casefold()}), None)


def public_demo_accounts() -> list[dict[str, object]]:
    return [customer.model_dump(mode="json") for customer in DEMO_CUSTOMERS]
