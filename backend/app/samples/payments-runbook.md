# Payment Service Runbook

Owner: Payments on-call. Read this when the Payment Service alert fires.

## Alert: error rate above 2 percent

The on-call engineer is paged when the Payment Service error rate goes above 2 percent. Start by checking whether the Stripe API is slow. The Payment Service retries a timed-out Stripe charge up to 3 times, starting at 2 seconds, before it marks the payment as FAILED.

## Symptom: orders stuck in PENDING

If orders stay in PENDING, the Payment Service is probably down or slow. The Order Service retries pending orders every 5 minutes, so do not resubmit them by hand. Customers are not charged twice because every request carries an Idempotency-Key that the Payment Service keeps in Redis for 24 hours.

## Symptom: duplicate charge reported

Look the payment up in the Payments Database. Only the Payment Service may access this database, so use the read-only replica from the bastion host. A repeated Idempotency-Key must return the first result. If two charges exist for one key, escalate to the Payments lead.

## Refunds

Refunds are written to the Payments Database by the Payment Service and sent to Stripe. Support agents start a refund from the ShopDesk admin tool, which calls the Payment Service refund endpoint.

## Recovery checklist

1. Confirm the /health endpoint of the Payment Service responds.
2. Confirm Redis is reachable, because idempotency keys live there.
3. Watch the PENDING order count fall as the Order Service retries.
