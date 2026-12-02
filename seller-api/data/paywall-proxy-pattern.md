# The paywall proxy pattern

Source: original notes written for this demo, 2026-12
Summary: Putting payment in front of a web service without changing the service.

A paywall proxy stands in front of an ordinary web service and handles payment so the service does not have to. Requests reach the proxy first. Unpaid ones get a payment challenge. Paid ones are passed through untouched.

The benefit is separation. The service behind the proxy stays a normal HTTP application with no Lightning code, no wallet and no pricing logic. Prices, free paths and token lifetimes live in the proxy's configuration.

It also means an existing API can be put behind a paywall without changing it. The cost is one more moving part to run, and the proxy needs its own connection to a node that can issue invoices.
