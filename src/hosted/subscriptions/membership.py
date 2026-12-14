"""Account-facing subscription operations composed with a verified provider."""
from dataclasses import dataclass

from hosted.firestore.ids import require_user_id
from .contracts import BillingConflict, ProviderState, VerifiedNoEffect, utc
from .reconciliation import covered_until


@dataclass(frozen=True)
class HostedCheckout:
    customer_id: str
    session_id: str
    url: str


class Membership:
    def __init__(self, authority, provider, *, test_account_id=None):
        if authority.price != provider.price:
            raise ValueError('BILLING_PROVIDER_PRICE_MISMATCH')
        self.authority = authority
        self.provider = provider
        self.test_account_id = require_user_id(test_account_id) if test_account_id is not None else None

    def applies_to(self, account_id):
        return self.test_account_id is None or self.test_account_id == account_id

    def permits_editing(self, account_id):
        uid = require_user_id(account_id)
        row = self.authority.store.get(self.authority.path('accounts', uid))
        return bool(row and row.data['price'] == self.authority.price.fields()
                    and covered_until(row.data['coverage'], uid, utc(self.authority.clock())))

    def snapshot(self, account_id):
        result = self.authority.snapshot(authenticated_account_id=account_id)
        binding, operation = self.authority.operation_state(authenticated_account_id=account_id)
        result.update(connected=True,
                      plan={'amount_minor': self.authority.price.amount_minor,
                            'currency': self.authority.price.currency, 'interval': 'month'},
                      can_checkout=operation is None and (binding is None or result.get('can_checkout') is True),
                      can_resume=bool(operation and operation.get('checkout')),
                      can_manage=binding is not None)
        if operation and operation['parameters']['action'] == 'checkout':
            result['status'] = 'checking'
        elif result['status'] == 'unavailable':
            result['status'] = 'inactive'
        return result

    def checkout(self, account_id, operation_id):
        operation = self.authority.prepare(authenticated_account_id=account_id,
                                           operation_id=operation_id, action='checkout')
        if self.authority.claim_dispatch(authenticated_account_id=account_id, operation_id=operation_id):
            checkout = self.provider.create_checkout(account_id, operation['provider_key'], operation['parameters']['binding'])
            self.authority.record_checkout(authenticated_account_id=account_id, operation_id=operation_id,
                                           customer_id=checkout.customer_id, session_id=checkout.session_id)
            return checkout.url
        return self.resume_checkout(account_id)

    def resume_checkout(self, account_id):
        _, operation = self.authority.operation_state(authenticated_account_id=account_id)
        checkout = operation.get('checkout') if operation and operation['parameters']['action'] == 'checkout' else None
        if not checkout:
            raise BillingConflict('BILLING_CHECKOUT_RESULT_PENDING')
        return self.provider.resume_checkout(account_id, operation['provider_key'], checkout)

    def portal(self, account_id, operation_id):
        binding, _ = self.authority.operation_state(authenticated_account_id=account_id)
        if not binding:
            raise BillingConflict('BILLING_PORTAL_NOT_AVAILABLE')
        return self.provider.portal(account_id, binding, operation_id)

    def cancel(self, account_id, operation_id):
        operation = self.authority.prepare(authenticated_account_id=account_id,
                                           operation_id=operation_id, action='cancel')
        if operation['state'] == 'confirmed':
            return self.snapshot(account_id)
        if self.authority.claim_dispatch(authenticated_account_id=account_id, operation_id=operation_id):
            self.provider.cancel(account_id, operation)
        return self.refresh(account_id)

    def refresh(self, account_id):
        # A provider fetch never runs inside a retryable transaction. The ticket
        # fences both operation inspection and any subsequent state publication.
        ticket = self.authority.begin_reconciliation(authenticated_account_id=account_id)
        binding, operation = self.authority.operation_state(
            authenticated_account_id=account_id, include_confirmed_cancel=True)
        pending_checkout = operation and operation['parameters']['action'] == 'checkout'
        if (pending_checkout and operation.get('checkout')) or (binding and not pending_checkout):
            evidence = self.provider.observe(account_id, None if pending_checkout else binding, operation)
            if isinstance(evidence, ProviderState):
                self.authority.publish(ticket, evidence)
            elif isinstance(evidence, VerifiedNoEffect):
                self.authority.resolve_no_effect(ticket, evidence)
            elif evidence is not None:
                raise TypeError('BILLING_EVIDENCE_INVALID')
        return self.snapshot(account_id)

    def reconcile_event(self, event, raw_body):
        # Only accept an already verified provider event. The inbox records the
        # raw digest and deduplicates delivery. A replay retries reconciliation
        # if a previous delivery timed out after the inbox write.
        state = self.authority.record_event(event, raw_body, enrolled_account=self.test_account_id)
        if state == 'ignored':
            return
        owner = self.authority.store.get(self.authority.path('bindings', 'subscription:' + event.subscription_id))
        if not owner and event.checkout_id:
            owner = self.authority.store.get(self.authority.path('bindings', 'checkout:' + event.checkout_id))
        if owner:
            uid = require_user_id(owner.data['user_id'])
            if not self.applies_to(uid):
                raise BillingConflict('BILLING_ACCOUNT_OUTSIDE_TEST')
            if event.adjustment_invoice_id:
                invoice_path = self.authority.path('receipts', event.adjustment_invoice_id)
                ticket = self.authority.begin_reconciliation(authenticated_account_id=uid)
                receipt = self.authority.store.get(invoice_path)
                if receipt:
                    binding = {name: receipt.data[name] for name in ('customer_id', 'subscription_id')}
                    if binding['subscription_id'] != event.subscription_id:
                        raise BillingConflict('BILLING_ADJUSTMENT_BINDING_MISMATCH')
                    invoice = self.provider.adjusted_invoice(uid, binding, event.adjustment_invoice_id)
                    if invoice is None:
                        raise BillingConflict('BILLING_ADJUSTMENT_UNVERIFIED')
                    self.authority.publish_adjustment(ticket, invoice)
                    current, pending = self.authority.operation_state(authenticated_account_id=uid)
                    if pending and pending['parameters']['action'] == 'cancel' and current == binding:
                        self.refresh(uid)
                    return
            self.refresh(uid)

    def dashboard_snapshot(self):
        now = utc(self.authority.clock())
        scope = list(self.authority.scope.parts())
        def read(tx):
            accounts = tx.query_collection(('billing_accounts',), field='scope', value=scope)
            receipts = tx.query_collection(('billing_receipts',), field='scope', value=scope)
            active = canceled = pending = outstanding = 0
            for row in accounts:
                account = row.data
                if covered_until(account['coverage'], account['user_id'], now):
                    active += 1
                if self.authority.cancellation_confirmed(account):
                    canceled += 1
                if account['operation']:
                    pending += 1
                if account['collection'] == 'pending':
                    outstanding += 1
            return {'schema_version': 2, 'source': 'stripe', 'mode': self.authority.scope.mode,
                    'observed_at': now.isoformat(), 'currency': self.authority.price.currency,
                    'active_memberships': active, 'confirmed_cancellations': canceled,
                    'pending_operations': pending, 'outstanding_accounts': outstanding,
                    'paid_invoices': len(receipts),
                    'paid_recurring_subtotal_minor': sum(row.data['amount_minor'] for row in receipts),
                    'refunded_minor': sum(row.data.get('refunded_minor', 0) for row in receipts),
                    'pending_refunds': sum(row.data.get('refund_pending', False) for row in receipts),
                    'failed_refunds': sum(row.data.get('refund_failed', False) for row in receipts),
                    'open_disputes': sum(row.data.get('dispute') in {'open', 'inquiry'} for row in receipts),
                    'lost_disputes': sum(row.data.get('dispute') == 'lost' for row in receipts)}
        return self.authority.store.run_transaction(read)
