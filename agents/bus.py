"""
bus.py  -  the message bus: every message, request, answer and decision of the agents, with its time
=====================================================================================================
One record per item:  [t (min from 06:00 day 1), code, kind, ref, text, extra]
  kind  M = message, R = request, A = accepted, X = declined, D = decision taken by an agent on its own
  ref   the trailer / bay / door the item is about ("" if none)
Requests carry a number (rid); the answer (A or X) carries the same rid, so the page can pair them.
"""
from __future__ import annotations


class Bus:
    def __init__(self):
        self.items = []          # [t, code, kind, ref, text, rid]
        self.n_req = 0

    def msg(self, t, code, ref, text):
        self.items.append([round(float(t), 2), code, "M", str(ref), text, 0])

    def decision(self, t, code, ref, text):
        self.items.append([round(float(t), 2), code, "D", str(ref), text, 0])

    def request(self, t, code, ref, text):
        self.n_req += 1
        self.items.append([round(float(t), 2), code, "R", str(ref), text, self.n_req])
        return self.n_req

    def answer(self, t, code, rid, ok, ref, text):
        self.items.append([round(float(t), 2), code, "A" if ok else "X", str(ref), text, rid])

    def sorted(self):
        order = {"R": 0, "A": 1, "X": 1, "M": 2, "D": 3}
        return sorted(self.items, key=lambda r: (r[0], order[r[2]], r[5]))
