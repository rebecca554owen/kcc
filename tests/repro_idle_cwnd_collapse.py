#!/usr/bin/env python3
"""Reproduce the production idle/low-traffic cwnd collapse from kcc_model formulas.

Observed on dmit: after restart carriers had cwnd ~400-560 (bw ~300 Mbps);
after ~3h of low-rate YouTube traffic several carriers reported bw=138800bps,
min_rtt=85ms, cwnd_gain=2 -> cwnd 6-8.

The KCC bandwidth filter is a 10-round minmax window; a non-app-limited low
sample after a long gap re-anchors the window (Linux minmax_running_max:
val.t - s[2].t > win -> reset). This script mirrors that call sequence.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kcc_model import Kcc, KCC_CWND_GAIN, BBR_UNIT

WIN = 10

class Minmax:
    def __init__(self):
        self.s = [[0, 0], [0, 0], [0, 0]]

    def get(self):
        return self.s[0][1]

    def reset(self, t, v):
        self.s = [[t, v], [t, v], [t, v]]
        return v

    def _subwin(self, t, v):
        dt = t - self.s[0][0]
        if dt > WIN:
            self.s[0], self.s[1], self.s[2] = self.s[1], self.s[2], [t, v]
            if t - self.s[0][0] > WIN:
                self.s[0], self.s[1], self.s[2] = self.s[1], self.s[2], [t, v]
        elif self.s[1][0] == self.s[0][0] and dt > WIN // 4:
            self.s[1] = self.s[2] = [t, v]
        elif self.s[2][0] == self.s[1][0] and dt > WIN // 2:
            self.s[2] = [t, v]
        return self.s[0][1]

    def running_max(self, t, v):
        if v >= self.s[0][1] or t - self.s[2][0] > WIN:
            return self.reset(t, v)
        if v >= self.s[1][1]:
            self.s[1] = self.s[2] = [t, v]
        elif v >= self.s[2][1]:
            self.s[2] = [t, v]
        return self._subwin(t, v)

def bw_unit_from_bps(bps, mss=1448):
    # inverse of kcc_get_info: bps = kcc_bw * mss * USEC_PER_SEC >> BW_SCALE
    return int(bps * (1 << 24) / (mss * 8 * 1_000_000))

def main():
    rtt_us = 85000
    k = Kcc(t_prop_us=rtt_us)
    k.min_rtt_us = rtt_us
    k.mode = 1  # PROBE_BW (cwnd_gain=2.0)
    m = Minmax()
    m.reset(0, 0)

    high = bw_unit_from_bps(300_000_000)
    low = bw_unit_from_bps(138_800)
    t = 0
    for _ in range(30):
        t += 1
        m.running_max(t, high)   # high-rate steady state
    hi = m.get()
    hi_cwnd = k.cwnd_target(hi, KCC_CWND_GAIN)
    print('steady high: bw_unit=%d  cwnd_target=%d segs' % (hi, hi_cwnd))

    # low-rate period: app-limited below the old max -> tcp_kcc.c:4355 skips feeding
    t += 30
    print('after 30 low app-limited rounds (no minmax feed): bw_unit=%d' % m.get())

    # a not-app-limited low sample arrives: !rs->is_app_limited is true -> minmax called
    t += 1
    m.running_max(t, low)
    lo = m.get()
    lo_cwnd = k.cwnd_target(lo, KCC_CWND_GAIN)
    print('after one non-app-limited low sample: bw_unit=%d  cwnd_target=%d segs' % (lo, lo_cwnd))
    print('observed production: bw=138800bps, cwnd=6-8 segs -> reproduced =', lo_cwnd <= 40)

if __name__ == '__main__':
    main()
