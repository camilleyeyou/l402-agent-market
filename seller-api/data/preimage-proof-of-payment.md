# The preimage as proof of payment

Source: original notes written for this demo, 2026-12
Summary: How a payer ends up with a receipt anyone can verify.

Before creating an invoice, the receiver picks a random secret called the preimage and hashes it. Only the hash goes into the invoice. The secret stays private.

A Lightning payment completes at the moment the receiver reveals the preimage to claim the money. The payer ends up holding a value that hashes to the payment hash in the invoice, and nobody could have produced that value without the receiver releasing it.

So the preimage works as a receipt that anyone can check with one hash calculation. No database lookup and no call to the receiver are needed, which is what makes it useful for machine-to-machine payments.
