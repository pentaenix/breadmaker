"""Synthetic server contracts only: no provider accounts, network or credentials."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import hmac
import json

import pytest

from hosted.firestore.memory import MemoryDocumentStore
from hosted.subscriptions.contracts import (BillingConflict, CancellationClearance, MonthlyPrice, PaidInvoice,
    ProviderState, Scope, VerifiedEvent, VerifiedNoEffect)
from hosted.subscriptions.reconciliation import SubscriptionAuthority

UID = 'usr_' + 'a' * 32
OTHER = 'usr_' + 'b' * 32
START = datetime(2026, 1, 31, tzinfo=timezone.utc)
END = datetime(2026, 2, 28, tzinfo=timezone.utc)
SCOPE = Scope('synthetic', 'merchant_one', 'test')
PRICE = MonthlyPrice(SCOPE, 'monthly', 499, 'USD')  # Test fixture, not a product decision.


def authority(store=None, *, price=PRICE, now=START):
    return SubscriptionAuthority(store or MemoryDocumentStore(), price=price, clock=lambda: now)


def invoice(**changes):
    return replace(PaidInvoice(SCOPE, UID, 'customer', 'subscription', 'invoice',
                              'monthly', 499, 'USD', START, END), **changes)


def provider(*, operation_key=None, invoices=None, **changes):
    return ProviderState(SCOPE, 'customer', 'subscription', START, True, 'clear',
                         (invoice(),) if invoices is None else invoices,
                         operation_key=operation_key, **changes)


def checkout(service, uid=UID, operation_id='checkout'):
    prepared = service.prepare(authenticated_account_id=uid, operation_id=operation_id, action='checkout')
    assert service.claim_dispatch(authenticated_account_id=uid, operation_id=operation_id)
    return prepared


def active(service):
    operation = checkout(service)
    ticket = service.begin_reconciliation(authenticated_account_id=UID)
    service.publish(ticket, provider(operation_key=operation['provider_key']))
    return service.snapshot(authenticated_account_id=UID)


def test_operation_restart_retry_concurrency_and_immutable_replay():
    service = authority()
    service.store.retry_next_transaction()
    first = service.prepare(authenticated_account_id=UID, operation_id='a', action='checkout')
    assert first == service.prepare(authenticated_account_id=UID, operation_id='a', action='checkout')
    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(lambda _: service.claim_dispatch(authenticated_account_id=UID, operation_id='a'), range(2)))
    assert sorted(claims) == [False, True]
    restarted = authority(service.store)
    assert not restarted.claim_dispatch(authenticated_account_id=UID, operation_id='a')
    with pytest.raises(BillingConflict, match='UNRESOLVED'):
        restarted.prepare(authenticated_account_id=UID, operation_id='new', action='checkout')
    with pytest.raises(BillingConflict, match='PARAMETERS_CHANGED'):
        restarted.prepare(authenticated_account_id=UID, operation_id='a', action='cancel')
    with pytest.raises(BillingConflict, match='NOT_CURRENT'):
        restarted.claim_dispatch(authenticated_account_id=OTHER, operation_id='a')


def test_concurrent_distinct_checkout_intents_lock_account():
    service = authority()
    def attempt(identifier):
        try:
            service.prepare(authenticated_account_id=UID, operation_id=identifier, action='checkout')
            return 'prepared'
        except BillingConflict:
            return 'blocked'
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt, ['first', 'second'])) == ['blocked', 'prepared']


def test_unknown_only_released_by_exact_no_effect_evidence():
    service = authority()
    op = checkout(service)
    ticket = service.begin_reconciliation(authenticated_account_id=UID)
    with pytest.raises(BillingConflict, match='PROOF_MISMATCH'):
        service.resolve_no_effect(ticket, VerifiedNoEffect(SCOPE, 'wrong', 'verified_lookup'))
    service.resolve_no_effect(ticket, VerifiedNoEffect(SCOPE, op['provider_key'], 'verified_lookup'))
    replay = service.prepare(authenticated_account_id=UID, operation_id='checkout', action='checkout')
    assert replay['state'] == 'no_effect'
    service.prepare(authenticated_account_id=UID, operation_id='new_consent', action='checkout')


@pytest.mark.parametrize('scope', [Scope('other', 'merchant_one', 'test'),
    Scope('synthetic', 'other', 'test'), Scope('synthetic', 'merchant_one', 'live')])
def test_scope_isolation(scope):
    service = authority()
    op = checkout(service)
    ticket = service.begin_reconciliation(authenticated_account_id=UID)
    with pytest.raises(BillingConflict, match='SCOPE_MISMATCH'):
        service.publish(ticket, replace(provider(operation_key=op['provider_key']), scope=scope))
    isolated = authority(service.store, price=replace(PRICE, scope=scope))
    assert not isolated.snapshot(authenticated_account_id=UID)['connected']
    other_op = isolated.prepare(authenticated_account_id=UID, operation_id='checkout', action='checkout')
    assert op['provider_key'] != other_op['provider_key']


@pytest.mark.parametrize('changes', [dict(account_id=OTHER), dict(customer_id='other'),
    dict(subscription_id='other'), dict(price_id='other'), dict(amount_minor=500),
    dict(currency='MXN'), dict(scope=Scope('other', 'merchant_one', 'test'))])
def test_paid_invoice_must_match_server_bound_account_and_fixed_price(changes):
    service = authority()
    op = checkout(service)
    ticket = service.begin_reconciliation(authenticated_account_id=UID)
    with pytest.raises(BillingConflict, match='INVOICE_BINDING_MISMATCH'):
        service.publish(ticket, provider(operation_key=op['provider_key'], invoices=(invoice(**changes),)))
    assert not service.snapshot(authenticated_account_id=UID)['connected']


def test_provider_customer_cannot_be_claimed_by_another_account():
    service = authority()
    active(service)
    op = checkout(service, OTHER)
    ticket = service.begin_reconciliation(authenticated_account_id=OTHER)
    with pytest.raises(BillingConflict, match='ALREADY_OWNED'):
        service.publish(ticket, provider(operation_key=op['provider_key'], invoices=(invoice(account_id=OTHER),)))
    assert not service.snapshot(authenticated_account_id=OTHER)['connected']


def test_no_browser_redirect_or_uncorrelated_provider_state_can_bind_checkout():
    service = authority()
    checkout(service)
    ticket = service.begin_reconciliation(authenticated_account_id=UID)
    with pytest.raises(BillingConflict, match='PROOF_REQUIRED'):
        service.publish(ticket, provider())


@pytest.mark.parametrize('instant,expected', [(START-timedelta(microseconds=1), False),
    (START, True), (END-timedelta(microseconds=1), True), (END, False)])
def test_paid_boundaries_survive_failed_renewal(instant, expected):
    service = authority()
    active(service)
    service.clock = lambda: START + timedelta(days=10)
    ticket = service.begin_reconciliation(authenticated_account_id=UID)
    service.publish(ticket, replace(provider(invoices=()), observed_at=service.clock(), collection='pending'))
    service.clock = lambda: instant
    assert (service.snapshot(authenticated_account_id=UID)['status'] == 'active') is expected


def test_future_paid_interval_does_not_bridge_unpaid_gap():
    service = authority()
    op = checkout(service)
    future_start = END + timedelta(days=1)
    future = invoice(invoice_id='future', paid_from=future_start, paid_until=future_start+timedelta(days=28))
    ticket = service.begin_reconciliation(authenticated_account_id=UID)
    service.publish(ticket, provider(operation_key=op['provider_key'], invoices=(invoice(), future)))
    assert service.snapshot(authenticated_account_id=UID)['paid_until'] == END.isoformat()
    service.clock = lambda: END
    assert service.snapshot(authenticated_account_id=UID)['paid_until'] is None


def test_cancellation_requires_pending_collection_reconciliation_retains_paid_access():
    service = authority()
    active(service)
    op = service.prepare(authenticated_account_id=UID, operation_id='cancel', action='cancel')
    service.claim_dispatch(authenticated_account_id=UID, operation_id='cancel')
    ticket = service.begin_reconciliation(authenticated_account_id=UID)
    service.publish(ticket, replace(provider(operation_key=op['provider_key']), renewable=False, collection='pending'))
    snapshot = service.snapshot(authenticated_account_id=UID)
    assert not snapshot['cancellation_confirmed'] and snapshot['operation'] == 'checking'
    ticket = service.begin_reconciliation(authenticated_account_id=UID)
    clearance = CancellationClearance(SCOPE, op['provider_key'], 0, 0, 0)
    service.publish(ticket, replace(provider(operation_key=op['provider_key']), renewable=False, cancellation=clearance))
    snapshot = service.snapshot(authenticated_account_id=UID)
    assert snapshot['cancellation_confirmed'] and snapshot['operation'] is None
    assert snapshot['paid_until'] == END.isoformat() and snapshot['status'] == 'active'
    assert not snapshot['can_cancel']
    assert service.prepare(authenticated_account_id=UID, operation_id='cancel', action='cancel')['state'] == 'confirmed'
    ticket = service.begin_reconciliation(authenticated_account_id=UID)
    with pytest.raises(BillingConflict, match='REACTIVATION'):
        service.publish(ticket, provider())


def test_uncorrelated_cancel_read_does_not_fabricate_operation_success():
    service = authority()
    active(service)
    service.prepare(authenticated_account_id=UID, operation_id='cancel', action='cancel')
    service.claim_dispatch(authenticated_account_id=UID, operation_id='cancel')
    ticket = service.begin_reconciliation(authenticated_account_id=UID)
    service.publish(ticket, replace(provider(), renewable=False))
    assert not service.snapshot(authenticated_account_id=UID)['cancellation_confirmed']


@pytest.mark.parametrize('clearance', [None,
    CancellationClearance(SCOPE, 'wrong', 0, 0, 0),
    CancellationClearance(SCOPE, 'placeholder', 1, 0, 0),
    CancellationClearance(SCOPE, 'placeholder', 0, 1, 0),
    CancellationClearance(SCOPE, 'placeholder', 0, 0, 1)])
def test_renewal_status_flag_cannot_replace_invoice_and_race_clearance(clearance):
    service = authority()
    active(service)
    op = service.prepare(authenticated_account_id=UID, operation_id='cancel', action='cancel')
    service.claim_dispatch(authenticated_account_id=UID, operation_id='cancel')
    if clearance and clearance.operation_key == 'placeholder':
        clearance = replace(clearance, operation_key=op['provider_key'])
    ticket = service.begin_reconciliation(authenticated_account_id=UID)
    service.publish(ticket, replace(provider(operation_key=op['provider_key']), renewable=False, cancellation=clearance))
    snapshot = service.snapshot(authenticated_account_id=UID)
    assert snapshot['operation'] == 'checking' and not snapshot['cancellation_confirmed']


def test_transactions_read_before_writes_and_retry_without_external_effects():
    class StrictStore(MemoryDocumentStore):
        def run_transaction(self, callback, **kwargs):
            def strict(tx):
                class Guard:
                    written = False
                    def get(self, path):
                        assert not self.written, 'Firestore reads must precede writes'
                        return tx.get(path)
                    def create(self, path, data):
                        self.written = True
                        return tx.create(path, data)
                    def set(self, path, data):
                        self.written = True
                        return tx.set(path, data)
                return callback(Guard())
            return super().run_transaction(strict, **kwargs)
    store = StrictStore(retry_once=True)
    service = authority(store)
    active(service)
    store.retry_next_transaction()
    event(service)
    service.prepare(authenticated_account_id=UID, operation_id='cancel', action='cancel')
    service.claim_dispatch(authenticated_account_id=UID, operation_id='cancel')
    ticket = service.begin_reconciliation(authenticated_account_id=UID)
    operation = service.prepare(authenticated_account_id=UID, operation_id='cancel', action='cancel')
    clearance = CancellationClearance(SCOPE, operation['provider_key'], 0, 0, 0)
    store.retry_next_transaction()
    service.publish(ticket, replace(provider(operation_key=operation['provider_key']), renewable=False, cancellation=clearance))
    assert service.snapshot(authenticated_account_id=UID)['cancellation_confirmed']


def test_explicit_refund_revocation_cannot_be_undone_by_stale_paid_invoice():
    service = authority()
    active(service)
    revoked = START + timedelta(days=5)
    service.clock = lambda: revoked
    ticket = service.begin_reconciliation(authenticated_account_id=UID)
    service.publish(ticket, replace(provider(invoices=(invoice(revoked_at=revoked),)), observed_at=revoked))
    assert service.snapshot(authenticated_account_id=UID)['status'] == 'expired'
    ticket = service.begin_reconciliation(authenticated_account_id=UID)
    with pytest.raises(BillingConflict, match='RECEIPT_IMMUTABLE'):
        service.publish(ticket, replace(provider(), observed_at=revoked))


def test_parallel_reconciliation_and_expired_ticket_cannot_publish():
    service = authority()
    active(service)
    old = service.begin_reconciliation(authenticated_account_id=UID)
    current = service.begin_reconciliation(authenticated_account_id=UID)
    service.publish(current, provider())
    with pytest.raises(BillingConflict, match='STALE'):
        service.publish(old, provider())
    ticket = service.begin_reconciliation(authenticated_account_id=UID)
    service.clock = lambda: START + timedelta(seconds=121)
    with pytest.raises(BillingConflict, match='EXPIRED'):
        service.publish(ticket, provider())


def test_adjustment_reconciles_full_refund_failure_and_dispute_in_current_paid_period():
    service = authority()
    active(service)

    def current_status(**adjustment):
        ticket = service.begin_reconciliation(authenticated_account_id=UID)
        assert service.publish_adjustment(ticket, invoice(**adjustment))
        return service.snapshot(authenticated_account_id=UID)['status']

    assert current_status(refunded_minor=200, refund_pending=True) == 'active'
    assert current_status(refunded_minor=499) == 'expired'
    # Stripe can reverse an initially successful refund. Only a fresh read
    # through a generation ticket can reestablish the same paid interval.
    stale = service.begin_reconciliation(authenticated_account_id=UID)
    assert current_status(refund_failed=True) == 'active'
    with pytest.raises(BillingConflict, match='STALE'):
        service.publish_adjustment(stale, invoice(refunded_minor=499))
    assert current_status(dispute='inquiry') == 'active'
    assert current_status(dispute='open') == 'expired'
    assert current_status(dispute='won') == 'active'
    assert current_status(dispute='lost') == 'expired'
    assert len(service.store.query_collection(('billing_receipts',))) == 1


class SyntheticVerifier:
    """Test fixture HMAC, deliberately NOT a Stripe/Paddle signature algorithm."""
    def verify(self, raw_body, headers):
        if headers.get('age') != 'fresh' or not hmac.compare_digest(headers.get('signature', ''),
                hmac.new(b'synthetic-test-key', raw_body, sha256).hexdigest()):
            raise ValueError('SYNTHETIC_SIGNATURE_REJECTED')
        data = json.loads(raw_body)
        return VerifiedEvent(SCOPE, data['id'], data['subscription'])


def event(service, *, event_id='event', subscription='subscription', headers=None, extra=None):
    raw = json.dumps(dict(id=event_id, subscription=subscription, extra=extra)).encode()
    signed = dict(signature=hmac.new(b'synthetic-test-key', raw, sha256).hexdigest(), age='fresh')
    signed.update(headers or {})
    return service.receive_event(raw_body=raw, headers=signed, verifier=SyntheticVerifier())


def test_verified_event_dedupes_and_invalidates_old_provider_read_without_granting_access():
    service = authority()
    active(service)
    ticket = service.begin_reconciliation(authenticated_account_id=UID)
    assert event(service) == 'reconcile'
    with pytest.raises(BillingConflict, match='STALE'):
        service.publish(ticket, provider())
    fresh = service.begin_reconciliation(authenticated_account_id=UID)
    assert event(service) == 'reconcile'  # exact duplicate does not invalidate again
    service.publish(fresh, provider())
    assert event(service, event_id='older_event') == 'reconcile'  # order never grants
    assert service.snapshot(authenticated_account_id=UID)['paid_until'] == END.isoformat()
    with pytest.raises(BillingConflict, match='ID_COLLISION'):
        event(service, extra='different bytes')


@pytest.mark.parametrize('headers', [dict(signature='tampered'), dict(age='old')])
def test_unverified_or_replayed_signature_cannot_touch_ledger(headers):
    service = authority()
    with pytest.raises(ValueError, match='SIGNATURE_REJECTED'):
        event(service, headers=headers)
    assert service.store.query_collection(('billing_events',)) == []


def test_unknown_event_quarantines_and_event_receipts_and_snapshots_exclude_raw_secrets():
    service = authority()
    assert event(service, extra='raw-secret') == 'quarantined'
    assert not service.snapshot(authenticated_account_id=UID)['connected']
    event_row = service.store.query_collection(('billing_events',))[0].data
    assert 'raw-secret' not in json.dumps(dict(event_row))
    snapshot = active(service)
    encoded = json.dumps(snapshot)
    assert all(value not in encoded for value in [UID, 'customer', 'subscription_id', 'provider_key', 'invoice_id', 'https:'])
    assert not service.snapshot(authenticated_account_id=OTHER)['connected']


@pytest.mark.parametrize('changes', [dict(outcome='pending'), dict(outcome='failed'),
    dict(paid_until=START), dict(paid_from=START.replace(tzinfo=None)), dict(amount_minor=True)])
def test_invalid_payment_evidence_rejected(changes):
    with pytest.raises(ValueError):
        invoice(**changes)


def test_price_change_cannot_reinterpret_saved_operations():
    service = authority()
    checkout(service)
    changed = authority(service.store, price=replace(PRICE, amount_minor=999))
    with pytest.raises(BillingConflict, match='CONFIGURATION_CHANGED'):
        changed.snapshot(authenticated_account_id=UID)
