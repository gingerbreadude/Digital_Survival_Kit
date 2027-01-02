"""Which private channels an account opens: with codes it entered before, or because an admin opened them for it.

A kept code stops working when the code is replaced, like everywhere else. What an admin opened stays open until an
admin takes it back. Accounts are known by an id that is never used again, so a new account with an old name gets nothing."""
from hmac import compare_digest
import json
from threading import RLock


class Keys:
    def __init__(self, setting, set_setting, codes):
        self.setting, self.set_setting, self.codes, self.lock = setting, set_setting, codes, RLock()

    def all(self):
        return json.loads(self.setting("account_channels", "{}"))

    def change(self, who, work):
        with self.lock:
            every = self.all()
            mine = {"codes": {}, "given": [], "everything": "", **every.get(who, {})}
            work(mine)
            if mine["codes"] or mine["given"] or mine["everything"]:
                every[who] = mine
            else:
                every.pop(who, None)
            self.set_setting("account_channels", json.dumps(every))

    def look(self, who, every=None):
        """(channels opened with a code, channels an admin opened, does a kept code open everything)"""
        mine, codes, all_id = (self.all() if every is None else every).get(who, {}), self.codes(), self.setting("code_id")
        kept = {conv for conv, code in mine.get("codes", {}).items() if conv in codes and compare_digest(code, codes[conv]["id"])}
        return kept, {conv for conv in mine.get("given", []) if conv in codes}, bool(all_id and compare_digest(mine.get("everything", ""), all_id))

    def keep(self, who, conv, code):
        """conv: a channel, or "" for the code that opens everything."""
        self.change(who, lambda mine: mine["codes"].update({conv: code}) if conv else mine.update(everything=code))

    def drop(self, who, conv):
        """Only what the account kept itself."""
        self.change(who, lambda mine: mine["codes"].pop(conv, None) if conv else mine.update(everything=""))

    def give(self, who, conv, on):
        """Taking a channel back also forgets a code that the account kept for it."""
        def work(mine):
            mine["given"] = sorted({*mine["given"], conv} if on else {*mine["given"]} - {conv})
            if not on:
                mine["codes"].pop(conv, None)
        self.change(who, work)

    def new_channel(self, conv):
        """A channel that is made now opens for nobody, also when an old one had its name."""
        with self.lock:
            for who in self.all():
                self.give(who, conv, False)

    def only(self, people):
        """Forget accounts that are gone."""
        with self.lock:
            every = self.all()
            left = {who: mine for who, mine in every.items() if who in people}
            if left != every:
                self.set_setting("account_channels", json.dumps(left))
