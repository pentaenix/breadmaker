"""Provider reads publish through server generation CAS; events grant no access.

No network client, signature implementation, HTTP route or runtime wiring exists.
Adapters must reconcile current refunds/disputes and pending collection before
passing these trusted outputs. Snapshot omission is never proof of revocation.
"""
from hashlib import sha256

from hosted.billing import PaidPeriod
from .contracts import BillingConflict, ProviderState, utc
from .ledger import SubscriptionLedger


def _check_receipt(previous, data):
    if not previous:
        return
    original = dict(previous.data)
    original.pop('scope')
    original.setdefault('charged_minor', data['charged_minor'])
    changes = {'revoked_at', 'refunded_minor', 'refund_pending', 'refund_failed', 'dispute'}
    if ({k: v for k, v in original.items() if k not in changes}
            != {k: v for k, v in data.items() if k not in changes}
            or original.get('revoked_at') not in {None, data['revoked_at']}):
        raise BillingConflict('BILLING_RECEIPT_IMMUTABLE')


class SubscriptionAuthority(SubscriptionLedger):
    def receive_event(self, *, raw_body, headers, verifier):
        if not isinstance(raw_body, bytes) or not 0 < len(raw_body) <= 262144:
            raise ValueError('BILLING_EVENT_BODY_INVALID')
        # Verification and parsing are external to retryable transactions. This
        # port MUST reject tampering, old signatures and wrong merchant/mode.
        event = verifier.verify(raw_body, dict(headers))
        return self.record_event(event, raw_body)

    def record_event(self, event, raw_body, *, enrolled_account=None):
        if event.scope != self.scope or not isinstance(raw_body, bytes) or not 0 < len(raw_body) <= 262144:
            raise BillingConflict('BILLING_SCOPE_MISMATCH')
        digest = sha256(raw_body).hexdigest()
        event_path = self.path('events', event.event_id)

        def write(tx):
            previous = tx.get(event_path)
            if previous:
                if previous.data['body_sha256'] != digest:
                    raise BillingConflict('BILLING_EVENT_ID_COLLISION')
                return previous.data['state']
            binding = tx.get(self.path('bindings', 'subscription:' + event.subscription_id))
            if not binding and event.checkout_id:
                binding = tx.get(self.path('bindings', 'checkout:' + event.checkout_id))
            if enrolled_account is not None and (not binding or binding.data['user_id'] != enrolled_account):
                return 'ignored'
            account = self.account(tx, binding.data['user_id']) if binding else None
            state = 'reconcile' if account else 'quarantined'
            tx.create(event_path, dict(scope=list(self.scope.parts()), event_id=event.event_id,
                      subscription_id=event.subscription_id, body_sha256=digest, state=state,
                      user_id=account['user_id'] if account else None))
            if account:
                account['generation'] += 1
                current = account.get('binding') or {}
                if (event.adjustment_invoice_id is None
                        and current.get('subscription_id') == event.subscription_id):
                    account['cancellation_clearance_current'] = False
                self.save_account(tx, account)
            return state
        return self.store.run_transaction(write)

    def publish(self, ticket, state: ProviderState):
        if state.scope != self.scope:
            raise BillingConflict('BILLING_SCOPE_MISMATCH')
        now = utc(self.clock())
        if not utc(ticket.issued_at) <= utc(state.observed_at) <= now:
            raise BillingConflict('BILLING_PROVIDER_READ_TIME_INVALID')
        binding = dict(customer_id=state.customer_id, subscription_id=state.subscription_id)

        def write(tx):
            account = self.check_ticket(tx, ticket)
            operation_path = (self.operation_path(ticket.account_id, account['operation'])
                              if account['operation'] else None)
            operation = dict(tx.get(operation_path).data) if operation_path else None
            changes_binding = account['binding'] != binding
            if changes_binding:
                if (not operation or operation['state'] != 'unknown'
                        or operation['parameters']['action'] != 'checkout'
                        or state.operation_key != operation['provider_key']):
                    raise BillingConflict('BILLING_CHECKOUT_BINDING_PROOF_REQUIRED')
                checkout = operation.get('checkout')
                if checkout and checkout['customer_id'] != state.customer_id:
                    raise BillingConflict('BILLING_CHECKOUT_BINDING_MISMATCH')
                old = account['binding']
                if old and (not checkout or old['customer_id'] != state.customer_id
                            or not account['renewal_stopped'] or operation['parameters']['binding'] != old):
                    raise BillingConflict('BILLING_ACCOUNT_BINDING_MISMATCH')
            if account['renewal_stopped'] and state.renewable and not changes_binding:
                raise BillingConflict('BILLING_CANCELED_SUBSCRIPTION_REACTIVATION')
            binding_paths = [self.path('bindings', kind + ':' + binding[kind + '_id'])
                             for kind in ('customer', 'subscription')]
            for path in binding_paths:
                previous = tx.get(path)
                if previous and previous.data['user_id'] != ticket.account_id:
                    raise BillingConflict('BILLING_PROVIDER_BINDING_ALREADY_OWNED')
            receipts = []
            coverage = {item['invoice_id']: dict(item) for item in account['coverage']}
            for invoice in state.invoices:
                data = invoice.fields()
                if (invoice.scope != self.scope or invoice.account_id != ticket.account_id
                        or invoice.customer_id != state.customer_id
                        or invoice.subscription_id != state.subscription_id
                        or invoice.price_id != self.price.price_id
                        or invoice.amount_minor != self.price.amount_minor
                        or invoice.currency != self.price.currency):
                    raise BillingConflict('BILLING_PAID_INVOICE_BINDING_MISMATCH')
                path = self.path('receipts', invoice.invoice_id)
                previous = tx.get(path)
                _check_receipt(previous, data)
                receipts.append((path, dict(scope=list(self.scope.parts()), **data)))
                coverage[invoice.invoice_id] = data
            # Bound the account control document. Expired intervals leave this
            # projection only; financial receipts are separate retained records.
            account['coverage'] = [item for item in coverage.values()
                                   if utc_parse(item['paid_until']) > now]
            if len(account['coverage']) > 64:
                raise BillingConflict('BILLING_COVERAGE_LIMIT')
            if changes_binding and account['binding']:
                account.update(cancellation_operation_key=None, confirmed_cancellation_key=None,
                               confirmed_cancellation_operation_id=None,
                               cancellation_clearance=None, cancellation_clearance_current=False)
            account.update(binding=binding, renewal_stopped=not state.renewable,
                           collection=state.collection, observed_at=utc(state.observed_at).isoformat())
            clearance = state.cancellation
            # Retain the actual evidence independently of the operation lock.
            # Flags, absent operations and no-effect receipts cannot create it.
            if clearance is not None:
                if clearance.scope != self.scope:
                    raise BillingConflict('BILLING_CANCELLATION_SCOPE_MISMATCH')
                account['cancellation_clearance'] = dict(scope=list(clearance.scope.parts()),
                    operation_key=clearance.operation_key, observed_at=utc(state.observed_at).isoformat(),
                    pending_invoices=clearance.pending_invoices,
                    in_flight_attempts=clearance.in_flight_attempts,
                    unreversed_renewal_charges=clearance.unreversed_renewal_charges)
            account['cancellation_clearance_current'] = bool(clearance is not None
                and clearance.operation_key == account.get('cancellation_operation_key')
                and clearance.is_clear() and not state.renewable and state.collection == 'clear')
            if operation:
                matches = state.operation_key == operation['provider_key']
                checkout = operation['parameters']['action'] == 'checkout'
                cancel_confirmed = (not state.renewable and state.collection == 'clear'
                    and clearance is not None and clearance.scope == self.scope
                    and clearance.operation_key == operation['provider_key'] and clearance.is_clear())
                if operation['state'] == 'unknown' and matches and (checkout or cancel_confirmed):
                    operation['state'] = 'confirmed'
                    account['operation'] = None
                    account['last_operation'] = operation['operation_id']
                    if not checkout:
                        account['confirmed_cancellation_key'] = operation['provider_key']
                        account['confirmed_cancellation_operation_id'] = operation['operation_id']
            account['generation'] += 1
            # All validation/provider reads above precede the first write.
            for path in binding_paths:
                tx.set(path, dict(scope=list(self.scope.parts()), user_id=ticket.account_id))
            for path, data in receipts:
                tx.set(path, data)
            if operation_path:
                tx.set(operation_path, operation)
            self.save_account(tx, account)
        self.store.run_transaction(write)

    def publish_adjustment(self, ticket, invoice):
        if invoice.scope != self.scope or invoice.account_id != ticket.account_id:
            raise BillingConflict('BILLING_SCOPE_MISMATCH')
        data = invoice.fields()
        path = self.path('receipts', invoice.invoice_id)

        def write(tx):
            account = self.check_ticket(tx, ticket)
            row = tx.get(path)
            if row is None:
                return False
            _check_receipt(row, data)
            tx.set(path, dict(scope=list(self.scope.parts()), **data))
            account['coverage'] = [data if item['invoice_id'] == invoice.invoice_id else item
                                   for item in account['coverage']]
            account['generation'] += 1
            self.save_account(tx, account)
            return True

        return self.store.run_transaction(write)

    def snapshot(self, *, authenticated_account_id):
        # Read the atomic control projection, never raw receipts or event data.
        from hosted.firestore.ids import require_user_id
        uid = require_user_id(authenticated_account_id)
        def read(tx):
            account = self.account(tx, uid)
            if account['observed_at'] is None:
                return dict(schema_version=2, connected=False, status='unavailable', can_cancel=False)
            end = covered_until(account['coverage'], uid, utc(self.clock()))
            disputes = {row.get('dispute') for row in account['coverage']}
            operation = None
            cancellation_result = None
            if account['operation']:
                row = tx.get(self.operation_path(uid, account['operation']))
                operation = 'checking' if row.data['state'] == 'unknown' else 'prepared'
                if row.data['parameters']['action'] == 'cancel':
                    cancellation_result = 'checking'
            elif account.get('last_operation'):
                row = tx.get(self.operation_path(uid, account['last_operation']))
                if row.data['parameters']['action'] == 'cancel' and row.data['state'] == 'no_effect':
                    cancellation_result = 'no_effect'
            confirmed = self.cancellation_confirmed(account)
            if confirmed:
                cancellation_result = 'confirmed'
            # Public fields are explicit; provider keys/IDs/URLs/receipts never escape.
            return dict(schema_version=2, connected=True, status='active' if end else 'expired',
                    plan=dict(amount_minor=self.price.amount_minor, currency=self.price.currency,
                              interval='month'), paid_until=end.isoformat() if end else None,
                    payment_collection=account['collection'], verified_at=account['observed_at'],
                    dispute_status='open' if 'open' in disputes else ('lost' if 'lost' in disputes else 'none'),
                    cancel_at_period_end=account['renewal_stopped'],
                    cancellation_confirmed=confirmed, cancellation_result=cancellation_result,
                    operation=operation, can_checkout=self.can_rejoin(account, utc(self.clock())), can_manage=False,
                    can_cancel=bool(account['binding'] and not confirmed
                                    and account['operation'] is None))
        return self.store.run_transaction(read)


def utc_parse(value):
    from datetime import datetime
    return utc(datetime.fromisoformat(value))


def covered_until(rows, account_id, now):
    """Find only contiguous paid coverage from now; never bridge a payment gap."""
    end = now
    for row in sorted(rows, key=lambda item: item['paid_from']):
        if (row.get('dispute') in {'open', 'lost'}
                or row.get('refunded_minor', 0) >= row.get('charged_minor', row['amount_minor'])):
            continue
        period = PaidPeriod(row['user_id'], utc_parse(row['paid_from']), utc_parse(row['paid_until']),
                            revoked_at=utc_parse(row['revoked_at']) if row['revoked_at'] else None)
        effective_end = min(period.paid_until, period.revoked_at or period.paid_until)
        if period.account_id == account_id and period.paid_from <= end < effective_end:
            end = effective_end
    return end if end > now else None
