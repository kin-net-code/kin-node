# Pioneer transport fixtures

These four small source fixtures preserve the exact reviewed staged shell
composition for local regression tests. They contain no private account names,
credentials, or user-directory locations. They are stored as text and are never
installed or executed as a service by the tests. The original staging packet
and gateway patch are not part of this repository.

The original bridge hash, supporting source hashes, and the complete replacement
bridge are recorded in `../../transport-recovery-spec.json`. `test_transport.py`
redirects component imports to this checkout and substitutes in-memory sockets
and a fake command operator. It tests the actual byte-preserved adapter chain
without any installed-path reads, host commands, or network connections.

These fixtures establish reviewed source behavior. They do not attest to the
installed gateway. The recovery installer must check the existing installation
against the specification before changing its transport.
