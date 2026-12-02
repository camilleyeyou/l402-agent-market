# Why tiny payments need different rails

Source: original notes written for this demo, 2026-12
Summary: Why card networks struggle with one-cent sales and what that opens up.

Card networks charge a fixed amount per transaction on top of a percentage. That fixed part makes a one-cent sale lose money, so card-based services fall back on subscriptions, prepaid credit or free tiers with accounts.

Lightning has no such floor. One bitcoin is 100 million satoshis, and a payment of a few satoshis is routine. Settlement is final in about a second and needs no account with the seller.

That opens up pricing per request, per document or per second of use. It matters most for software buyers, which cannot fill in a signup form but can pay an invoice.
