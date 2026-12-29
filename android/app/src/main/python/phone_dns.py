"""Opt-in Android DNSPod resolver. Only the validated hostname reaches DNS."""

import time

import dns.exception
import dns.flags
import dns.message
import dns.query
import dns.rcode

from fetch import _checked_ips, _dns_name

PRIMARY = "119.29.29.29"


def lookup(host, end):
    if not _dns_name(host):
        return ()
    end = min(end, time.monotonic() + 2.5)
    for kind in ("A", "AAAA"):
        remaining = end - time.monotonic()
        if remaining <= 0:
            break
        try:
            request = dns.message.make_query(host.rstrip(".") + ".", kind)
            reply = dns.query.udp(
                request, PRIMARY, timeout=min(1.5, remaining), raise_on_truncation=True
            )
            if (
                not request.is_response(reply)
                or reply.flags & dns.flags.TC
                or reply.rcode() != dns.rcode.NOERROR
            ):
                break
            # Follow only the answer chain for this question. Never use additional
            # records, send a follow-up for an alias or accept local addresses.
            answer = reply.resolve_chaining().answer
            if answer:
                valid = _checked_ips(record.address for record in answer)
                if valid:
                    return valid
        except (dns.exception.DNSException, OSError, ValueError):
            break
    return ()
