"""Reviewed, source-bound Pioneer bridge error propagation transformation.

This module changes bytes only. It does not access installed paths, change
services, alter peer authentication, or make any network / IPC connection.
The baseline is the permitted staged shell bridge, not an installed attestation.
"""
import hashlib


BRIDGE_SOURCE_SHA256 = "86cab6604a9a11a57e45553295bc9209fa1438a9d5da6e557567858b015ab926"


def patch_bridge(source):
    if hashlib.sha256(source).hexdigest() != BRIDGE_SOURCE_SHA256:
        raise ValueError("bridge source does not match the reviewed staged baseline")
    changes = (
        (b"from operator_core import HostOperator\n",
         b"from operator_core import HostOperator, OperatorError\n"),
        (b"    except RuntimeError:\n        response = {'ok': False, 'error': 'operator_unavailable'}\n",
         b"    except OperatorError as exc:\n        response = {'ok': False, 'error': exc.code}\n"
         b"    except RuntimeError:\n        response = {'ok': False, 'error': 'operator_unavailable'}\n"),
    )
    for before, after in changes:
        if source.count(before) != 1:
            raise ValueError("reviewed bridge transformation anchor is not unique")
        source = source.replace(before, after, 1)
    return source
