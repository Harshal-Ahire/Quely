# ShopFlow Platform Architecture

Engineering onboarding guide · Version 2.4 · Owned by the Platform Team

## 1. Overview

ShopFlow is an online shopping platform built from small backend services. Customers use the Web App and the Mobile App to browse products, place orders and pay. Both apps talk only to the API Gateway, and never call internal services directly.

The platform has six core services: the API Gateway, the Auth Service, the Order Service, the Inventory Service, the Payment Service and the Notification Service. Data is kept in PostgreSQL, Redis and a Kafka topic named orders.events.

## 2. Services and responsibilities

| Service | Responsibility |
| --- | --- |
| API Gateway | Single entry point for all client traffic |
| Auth Service | Validates login tokens and user permissions |
| Order Service | Creates and tracks customer orders |
| Inventory Service | Keeps stock counts and reserves items |
| Payment Service | Charges customers and records payments |
| Notification Service | Sends email and SMS messages to customers |

## 3. Request flow

The API Gateway forwards every incoming request to the Auth Service for JWT validation. Requests with an invalid token are rejected at the gateway and never reach another service.

After validation, the API Gateway routes order requests to the Order Service over HTTPS. The Order Service is the owner of the order lifecycle and decides the status of every order.

The Web App and the Mobile App send requests to the API Gateway only. The Auth Service does not call any other service.

## 4. Order processing

When a customer places an order, the following steps happen in order:

1. The Order Service saves the new order in the Orders Database with the status PENDING.
2. The Order Service calls the Inventory Service to reserve the items in the order.
3. The Order Service calls the Payment Service to charge the customer.
4. When payment succeeds, the Order Service changes the order status to CONFIRMED.
5. The Order Service publishes an OrderCreated event to the Kafka topic orders.events.

If the Inventory Service cannot reserve the items, the Order Service cancels the order and does not call the Payment Service.

## 5. Payment processing

The Payment Service charges customers by calling the Stripe API. The Payment Service never stores card numbers. Stripe holds all card data.

Every payment request carries an Idempotency-Key header. The Payment Service stores each key in Redis for 24 hours, so a repeated request with the same key returns the first result and does not charge the customer twice.

The Payment Service writes every completed transaction to the Payments Database. The Payments Database is a PostgreSQL database that only the Payment Service may access.

If the Stripe API times out, the Payment Service retries the charge up to 3 times with exponential backoff, starting at 2 seconds. After the third failed attempt, the Payment Service marks the payment as FAILED and returns an error to the Order Service.

## 6. Events and notifications

The Notification Service subscribes to the Kafka topic orders.events. When it receives an OrderCreated event, the Notification Service sends a confirmation email to the customer.

The Inventory Service also subscribes to orders.events so that it can release reserved stock when an order is cancelled. The Notification Service sends SMS messages through an external provider called Twilio.

## 7. Data storage

The Orders Database is a PostgreSQL database used by the Order Service. It stores orders and order items.

The Payments Database is a separate PostgreSQL database used by the Payment Service. It stores transactions and refunds.

The Inventory Service stores stock counts in the Inventory Database, a PostgreSQL database that no other service reads.

Redis is used by the Payment Service for idempotency keys, and by the Auth Service to cache validated tokens for 5 minutes.

## 8. Failure handling

If the Payment Service is down, the Order Service cannot confirm orders. New orders stay in the PENDING status until the Payment Service recovers, and the Order Service retries them every 5 minutes.

If the Auth Service is down, the API Gateway rejects all requests with a 503 error, because no token can be validated. Customers cannot browse or order until the Auth Service recovers.

If Kafka is unavailable, the Order Service still confirms orders, but confirmation emails are delayed. The Notification Service sends the delayed emails once Kafka is reachable again.

If the Notification Service is down, orders and payments are not affected. Only customer emails and SMS messages are delayed.

## 9. Operations

All services run in Docker containers on Kubernetes. Each service exposes a /health endpoint that the platform checks every 10 seconds. Logs from every service are collected in a central logging system, and the on-call engineer is alerted when the error rate of the Payment Service goes above 2 percent.
