"""Regressions for the independent review of 8cb53db. Synthetic authority only."""
from dataclasses import replace
from types import SimpleNamespace
import pytest

from hosted.subscriptions.contracts import (BillingConflict, CancellationClearance,
    VerifiedNoEffect, require_current_principal)
from tests.unit import test_subscription_authority as f


def cancel(service, *, operation_id='cancel', charges=0):
    operation = service.prepare(authenticated_account_id=f.UID, operation_id=operation_id, action='cancel')
    service.claim_dispatch(authenticated_account_id=f.UID, operation_id=operation_id)
    clearance = CancellationClearance(f.SCOPE, operation['provider_key'], 0, 0, charges)
    service.publish(service.begin_reconciliation(authenticated_account_id=f.UID),
        replace(f.provider(operation_key=operation['provider_key']), renewable=False, cancellation=clearance))
    return operation, clearance


def test_checkout_flags_and_absent_operation_never_infer_cancellation_success():
    service = f.authority()
    operation = f.checkout(service)
    clearance = CancellationClearance(f.SCOPE, 'external_cancel', 0, 0, 1)
    service.publish(service.begin_reconciliation(authenticated_account_id=f.UID),
        replace(f.provider(operation_key=operation['provider_key']), renewable=False, cancellation=clearance))
    snapshot = service.snapshot(authenticated_account_id=f.UID)
    assert snapshot['operation'] is None and not snapshot['cancellation_confirmed']
    assert snapshot['can_cancel']
    stored = service.store.get(service.path('accounts', f.UID)).data
    assert stored['cancellation_clearance']['unreversed_renewal_charges'] == 1
    assert not f.authority(service.store).snapshot(authenticated_account_id=f.UID)['cancellation_confirmed']


def test_verified_no_effect_does_not_clear_outstanding_charge_and_allows_explicit_retry():
    service = f.authority()
    f.active(service)
    operation, _ = cancel(service, charges=1)
    service.resolve_no_effect(service.begin_reconciliation(authenticated_account_id=f.UID),
        VerifiedNoEffect(f.SCOPE, operation['provider_key'], 'conclusive_no_effect'))
    snapshot = f.authority(service.store).snapshot(authenticated_account_id=f.UID)
    assert snapshot['operation'] is None and snapshot['cancellation_result'] == 'no_effect'
    assert not snapshot['cancellation_confirmed'] and snapshot['can_cancel']
    assert snapshot['paid_until'] == f.END.isoformat()
    assert service.store.get(service.path('accounts', f.UID)).data['cancellation_clearance']['unreversed_renewal_charges'] == 1
    # Another bare collection/status result cannot erase the adverse evidence.
    service.publish(service.begin_reconciliation(authenticated_account_id=f.UID),
        replace(f.provider(), renewable=False))
    assert not service.snapshot(authenticated_account_id=f.UID)['cancellation_confirmed']
    retry = service.prepare(authenticated_account_id=f.UID, operation_id='new_consent', action='cancel')
    assert retry['provider_key'] != operation['provider_key']
    assert service.prepare(authenticated_account_id=f.UID, operation_id='cancel', action='cancel')['state'] == 'no_effect'


def test_success_requires_durable_matching_clearance_and_confirmation_receipt():
    service = f.authority()
    f.active(service)
    operation, clearance = cancel(service)
    restarted = f.authority(service.store)
    assert restarted.snapshot(authenticated_account_id=f.UID)['cancellation_confirmed']
    stored = service.store.get(service.path('accounts', f.UID)).data
    assert stored['confirmed_cancellation_key'] == operation['provider_key']
    assert stored['cancellation_clearance']['operation_key'] == operation['provider_key']
    # A new adverse read invalidates the claim even with no active operation.
    restarted.publish(restarted.begin_reconciliation(authenticated_account_id=f.UID),
        replace(f.provider(), renewable=False, cancellation=replace(clearance, unreversed_renewal_charges=1)))
    assert not restarted.snapshot(authenticated_account_id=f.UID)['cancellation_confirmed']
    restarted.publish(restarted.begin_reconciliation(authenticated_account_id=f.UID),
        replace(f.provider(), renewable=False))
    assert not restarted.snapshot(authenticated_account_id=f.UID)['cancellation_confirmed']
    # Only fresh matching complete evidence can restore the earlier confirmation.
    restarted.publish(restarted.begin_reconciliation(authenticated_account_id=f.UID),
        replace(f.provider(), renewable=False, cancellation=clearance))
    assert restarted.snapshot(authenticated_account_id=f.UID)['cancellation_confirmed']


def test_new_event_and_new_request_cannot_reuse_previous_confirmation_authority():
    service = f.authority()
    f.active(service)
    _, clearance = cancel(service)
    f.event(service)
    assert not service.snapshot(authenticated_account_id=f.UID)['cancellation_confirmed']
    new = service.prepare(authenticated_account_id=f.UID, operation_id='cleanup_request', action='cancel')
    service.claim_dispatch(authenticated_account_id=f.UID, operation_id='cleanup_request')
    service.resolve_no_effect(service.begin_reconciliation(authenticated_account_id=f.UID),
        VerifiedNoEffect(f.SCOPE, new['provider_key'], 'verified_no_effect'))
    service.publish(service.begin_reconciliation(authenticated_account_id=f.UID),
        replace(f.provider(), renewable=False, cancellation=clearance))
    assert not service.snapshot(authenticated_account_id=f.UID)['cancellation_confirmed']


@pytest.mark.parametrize('principal,expected_user,expected_session', [
    (None, f.UID, 'session_a'),
    (SimpleNamespace(user_id=f.OTHER, session_id='session_a'), f.UID, 'session_a'),
    (SimpleNamespace(user_id=f.UID, session_id='session_b'), f.UID, 'session_a'),
    (SimpleNamespace(user_id=f.UID, session_id='session_a'), f.OTHER, 'session_a'),
    (SimpleNamespace(user_id=f.UID, session_id='session_a'), f.UID, None)])
def test_future_command_guard_requires_actual_server_principal_and_expected_session(principal, expected_user, expected_session):
    with pytest.raises(BillingConflict):
        require_current_principal(principal=principal, expected_account_id=expected_user,
                                  expected_session_id=expected_session)


def test_expected_identity_is_only_a_precondition_not_a_source_of_authority():
    assert require_current_principal(principal=SimpleNamespace(user_id=f.UID, session_id='session_a'),
        expected_account_id=f.UID, expected_session_id='session_a') == f.UID


def test_sandbox_membership_can_rejoin_after_confirmed_expiry():
    from dataclasses import replace
    from datetime import timedelta
    from hosted.subscriptions.contracts import CancellationClearance
    from test_subscription_authority import END, SCOPE, START, UID, authority, checkout, invoice, provider

    now = START
    ledger = authority()
    ledger.clock = lambda: now
    original = checkout(ledger)
    ledger.publish(ledger.begin_reconciliation(authenticated_account_id=UID),
                   provider(operation_key=original['provider_key']))
    cancel = ledger.prepare(authenticated_account_id=UID, operation_id='stop', action='cancel')
    ledger.claim_dispatch(authenticated_account_id=UID, operation_id='stop')
    ledger.publish(ledger.begin_reconciliation(authenticated_account_id=UID), replace(
        provider(operation_key=cancel['provider_key']), renewable=False,
        cancellation=CancellationClearance(SCOPE,cancel['provider_key'],0,0,0)))
    assert ledger.snapshot(authenticated_account_id=UID)['can_checkout'] is False

    now = END
    assert ledger.snapshot(authenticated_account_id=UID)['can_checkout'] is True
    renewed = checkout(ledger, operation_id='restart')
    ledger.record_checkout(authenticated_account_id=UID, operation_id='restart',
                           customer_id='customer', session_id='second_checkout')
    next_invoice = invoice(subscription_id='second_subscription', invoice_id='second_invoice',
                           paid_from=now, paid_until=now+timedelta(days=30))
    new_state = replace(provider(operation_key=renewed['provider_key'],invoices=(next_invoice,)),
                        subscription_id='second_subscription', observed_at=now)
    ledger.publish(ledger.begin_reconciliation(authenticated_account_id=UID),new_state)
    restored = ledger.snapshot(authenticated_account_id=UID)
    assert restored['status']=='active' and not restored['cancellation_confirmed']
    assert len(ledger.store.query_collection(('billing_receipts',)))==2
