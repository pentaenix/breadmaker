"""Trusted adapter outputs, NOT browser schemas or cryptographic verification.

An audited adapter must obtain paid invoices and collection state from the pinned
provider/merchant/environment. Constructing these types does not verify payment.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
import re
from typing import Mapping, Protocol

from hosted.billing import PaidPeriod
from hosted.firestore.ids import require_user_id


class BillingConflict(ValueError):
    pass


def require_current_principal(*, principal, expected_account_id, expected_session_id):
    """Future HTTP command guard: expected IDs are preconditions, not authority.

    The caller MUST obtain principal from the verified current server session and
    also enforce CSRF/Origin. A browser expectation cannot select the account.
    """
    if principal is None:
        raise BillingConflict('BILLING_AUTHENTICATION_REQUIRED')
    uid = require_user_id(principal.user_id)
    if (uid != expected_account_id or not expected_session_id
            or principal.session_id != expected_session_id):
        raise BillingConflict('BILLING_SESSION_CHANGED')
    return uid


def opaque(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,160}', value):
        raise ValueError('BILLING_IDENTIFIER_INVALID')
    return value


def utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('BILLING_AWARE_TIMESTAMP_REQUIRED')
    return value.astimezone(timezone.utc)


def key(*parts) -> str:
    return sha256(json.dumps(parts, separators=(',', ':'), ensure_ascii=True).encode()).hexdigest()


@dataclass(frozen=True)
class Scope:
    provider: str
    merchant: str
    mode: str

    def __post_init__(self):
        opaque(self.provider)
        opaque(self.merchant)
        if self.mode not in {'test', 'live'}:
            raise ValueError('BILLING_ENVIRONMENT_INVALID')

    def parts(self):
        return self.provider, self.merchant, self.mode


@dataclass(frozen=True)
class MonthlyPrice:
    scope: Scope
    price_id: str
    amount_minor: int
    currency: str

    def __post_init__(self):
        opaque(self.price_id)
        if type(self.amount_minor) is not int or self.amount_minor <= 0:
            raise ValueError('BILLING_AMOUNT_INVALID')
        if not isinstance(self.currency, str) or not re.fullmatch('[A-Z]{3}', self.currency):
            raise ValueError('BILLING_CURRENCY_INVALID')

    def fields(self):
        return dict(price_id=self.price_id, amount_minor=self.amount_minor,
                    currency=self.currency, interval='month', quantity=1)


@dataclass(frozen=True)
class PaidInvoice:
    scope: Scope
    account_id: str
    customer_id: str
    subscription_id: str
    invoice_id: str
    price_id: str
    amount_minor: int
    currency: str
    paid_from: datetime
    paid_until: datetime
    outcome: str = 'paid'
    revoked_at: datetime | None = None
    charged_minor: int | None = None
    refunded_minor: int = 0
    refund_pending: bool = False
    refund_failed: bool = False
    dispute: str = 'none'

    def __post_init__(self):
        require_user_id(self.account_id)
        for value in (self.customer_id, self.subscription_id, self.invoice_id, self.price_id):
            opaque(value)
        MonthlyPrice(self.scope, self.price_id, self.amount_minor, self.currency)
        PaidPeriod(self.account_id, self.paid_from, self.paid_until, revoked_at=self.revoked_at)
        if self.outcome != 'paid':
            raise ValueError('BILLING_SUCCESSFUL_PAYMENT_REQUIRED')
        charged = self.amount_minor if self.charged_minor is None else self.charged_minor
        if (type(charged) is not int or charged < self.amount_minor or type(self.refunded_minor) is not int
                or not 0 <= self.refunded_minor <= charged
                or any(type(flag) is not bool for flag in (self.refund_pending, self.refund_failed))
                or self.dispute not in {'none', 'inquiry', 'open', 'won', 'lost'}):
            raise ValueError('BILLING_ADJUSTMENT_INVALID')

    def fields(self):
        return dict(user_id=self.account_id, customer_id=self.customer_id,
                    subscription_id=self.subscription_id, invoice_id=self.invoice_id,
                    price_id=self.price_id, amount_minor=self.amount_minor,
                    currency=self.currency, paid_from=utc(self.paid_from).isoformat(),
                    paid_until=utc(self.paid_until).isoformat(),
                    revoked_at=utc(self.revoked_at).isoformat() if self.revoked_at else None,
                    charged_minor=self.amount_minor if self.charged_minor is None else self.charged_minor,
                    refunded_minor=self.refunded_minor, refund_pending=self.refund_pending,
                    refund_failed=self.refund_failed, dispute=self.dispute)


@dataclass(frozen=True)
class CancellationClearance:
    """Trusted adapter audit of collection since the saved cancel request.

    Zero outstanding work includes pending invoices, renewal/retry attempts and
    any renewal charge racing the request that has not been reversed. This is a
    provider integration requirement, not a promise derived from a status flag.
    """
    scope: Scope
    operation_key: str
    pending_invoices: int
    in_flight_attempts: int
    unreversed_renewal_charges: int

    def __post_init__(self):
        opaque(self.operation_key)
        if any(type(value) is not int or value < 0 for value in
               (self.pending_invoices, self.in_flight_attempts, self.unreversed_renewal_charges)):
            raise ValueError('BILLING_CANCELLATION_CLEARANCE_INVALID')

    def is_clear(self):
        return self.pending_invoices == self.in_flight_attempts == self.unreversed_renewal_charges == 0


@dataclass(frozen=True)
class ProviderState:
    scope: Scope
    customer_id: str
    subscription_id: str
    observed_at: datetime
    renewable: bool
    collection: str
    invoices: tuple[PaidInvoice, ...] = ()
    operation_key: str | None = None
    cancellation: CancellationClearance | None = None

    def __post_init__(self):
        opaque(self.customer_id)
        opaque(self.subscription_id)
        utc(self.observed_at)
        if type(self.renewable) is not bool or self.collection not in {'clear', 'pending', 'unknown'}:
            raise ValueError('BILLING_COLLECTION_STATE_INVALID')
        if not isinstance(self.invoices, tuple) or len(self.invoices) > 32:
            raise ValueError('BILLING_INVOICE_BATCH_INVALID')
        if len({invoice.invoice_id for invoice in self.invoices}) != len(self.invoices):
            raise ValueError('BILLING_DUPLICATE_INVOICE')
        if self.operation_key is not None:
            opaque(self.operation_key)


@dataclass(frozen=True)
class ReconciliationTicket:
    scope: Scope
    account_id: str
    generation: int
    issued_at: datetime


@dataclass(frozen=True)
class VerifiedNoEffect:
    """Adapter proves this exact operation never took effect and cannot later do so.

    A temporary 'not found', expired idempotency key or network error is NOT proof.
    """
    scope: Scope
    operation_key: str
    evidence_id: str

    def __post_init__(self):
        opaque(self.operation_key)
        opaque(self.evidence_id)


@dataclass(frozen=True)
class VerifiedEvent:
    scope: Scope
    event_id: str
    subscription_id: str
    checkout_id: str | None = None
    adjustment_invoice_id: str | None = None

    def __post_init__(self):
        opaque(self.event_id)
        opaque(self.subscription_id)
        if self.checkout_id is not None:
            opaque(self.checkout_id)
        if self.adjustment_invoice_id is not None:
            opaque(self.adjustment_invoice_id)


class EventVerifier(Protocol):
    """Must verify raw bytes, signature age, merchant and test/live before parsing."""
    def verify(self, raw_body: bytes, headers: Mapping[str, str]) -> VerifiedEvent: ...
