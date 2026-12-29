"""ERCOT's archive, which needs a free account. No test here talks to ERCOT or reads the real settings file."""
import json
import subprocess
import sys

import pandas as pd
import pytest

from ppf.ingest import ercot_archive as archive

USER, PASSWORD, KEY = "someone@example.com", "p=a#ss word", "0123abcd"


class Reply:
    def __init__(self, status=200, body=None, content=b""):
        self.status_code, self._body, self.content = status, body, content or json.dumps(body).encode()
        self.text = self.content.decode("utf-8", "replace")

    def json(self):
        return self._body


class Ercot:
    """Stands in for ERCOT: hands out tokens, keeps what it was asked, and answers from a list."""

    def __init__(self, *replies):
        self.replies, self.asked, self.tokens = list(replies), [], 0

    def __call__(self, method, url, **sent):
        if url == archive.SIGN_IN:
            self.tokens += 1
            self.signed_in_with = (url, sent)
            return Reply(body={"id_token": f"token{self.tokens}", "expires_in": "3600"})
        self.asked.append((method, url, sent))
        return self.replies.pop(0)


def signed_in(ercot, clock=lambda: 0.0, waits=None):
    return archive.Archive({"ERCOT_USERNAME": USER, "ERCOT_PASSWORD": PASSWORD, "ERCOT_SUBSCRIPTION_KEY": KEY},
                           send=ercot, wait=(waits if waits is not None else []).append, clock=clock)


def settings(tmp_path, text, encoding="utf-8"):
    path = tmp_path / ".env"
    path.write_bytes(text.encode(encoding))
    return path


def test_the_three_values_are_read_as_typed(tmp_path):
    path = settings(tmp_path, f"ERCOT_USERNAME={USER} \r\nERCOT_PASSWORD={PASSWORD}\r\nERCOT_SUBSCRIPTION_KEY={KEY}\r\n", "utf-8-sig")
    assert archive.account(path) == {"ERCOT_USERNAME": USER, "ERCOT_PASSWORD": PASSWORD, "ERCOT_SUBSCRIPTION_KEY": KEY}


def test_an_empty_value_is_named_and_the_filled_ones_are_not_shown(tmp_path):
    path = settings(tmp_path, f"ERCOT_USERNAME={USER}\nERCOT_PASSWORD=\n")
    with pytest.raises(archive.NotSetUp) as told:
        archive.account(path)
    assert "ERCOT_PASSWORD, ERCOT_SUBSCRIPTION_KEY" in str(told.value) and "ERCOT_USERNAME" not in str(told.value) and USER not in str(told.value)
    with pytest.raises(archive.NotSetUp):
        archive.account(tmp_path / "nothing" / ".env")


def test_nothing_secret_goes_into_an_address():
    ercot = Ercot(Reply(body={"_meta": {"totalPages": 1, "currentPage": 1}, "bundles": []}))
    signed_in(ercot).listed("NP6-86-CD", "bundle")
    url, sent = ercot.signed_in_with
    assert sent["data"]["username"] == USER and sent["data"]["password"] == PASSWORD and "params" not in sent
    method, asked, sent = ercot.asked[0]
    assert (method, asked) == ("GET", archive.API + "/bundle/np6-86-cd")
    assert sent["headers"] == {"Ocp-Apim-Subscription-Key": KEY, "Authorization": "Bearer token1"}
    assert not any(secret in url + asked + str(sent["params"]) for secret in (USER, PASSWORD, KEY))


def test_every_page_of_a_list_is_read_and_comes_back_oldest_first():
    page = lambda n, *docs: Reply(body={"_meta": {"totalPages": 2, "currentPage": n}, "bundles": [            # noqa: E731
        {"docId": i, "friendlyName": name, "postDatetime": posted} for i, name, posted in docs]})
    ercot = Ercot(page(1, (3, "SCED_202103", "2021-04-02T01:00:00"), (2, "SCED_202102", "2021-03-02T01:00:00")), page(2, (1, "SCED_202101", "2021-02-02T01:00:00")))
    files = signed_in(ercot).listed("NP6-86-CD", "bundle")
    assert [(f.doc_id, f.name) for f in files] == [(1, "SCED_202101"), (2, "SCED_202102"), (3, "SCED_202103")]
    assert [sent["params"]["page"] for _, _, sent in ercot.asked] == [1, 2]


def test_single_files_are_asked_for_by_number_and_must_come_back_as_a_zip():
    ercot = Ercot(Reply(content=b"PK\x03\x04rest"), Reply(content=b"<html>sorry</html>"))
    a = signed_in(ercot)
    assert a.download("NP6-86-CD", [1, 2]) == b"PK\x03\x04rest"
    method, url, sent = ercot.asked[0]
    assert (method, url, sent["json"]) == ("POST", archive.API + "/archive/np6-86-cd/download", {"docIds": [1, 2]})
    with pytest.raises(archive.Refused, match="not a zip"):
        a.download("NP6-86-CD", [1])
    with pytest.raises(ValueError, match="1,000"):
        a.download("NP6-86-CD", list(range(1001)))


def test_a_monthly_file_is_read_at_the_address_ercot_lists_for_it():
    ercot = Ercot(Reply(content=b"PK\x03\x04rest"), Reply(content=b"{}"))         # asking for one by number fails for the older price files
    a = signed_in(ercot)
    assert a.month("NP6-788-CD", -756356875) == b"PK\x03\x04rest"
    method, url, sent = ercot.asked[0]
    assert (method, url, sent["params"]) == ("GET", archive.API + "/bundle/np6-788-cd", {"download": -756356875})
    with pytest.raises(archive.Refused, match="not a zip"):
        a.month("NP6-788-CD", 1)


def test_a_list_can_be_cut_to_the_days_files_were_posted_on():
    ercot = Ercot(Reply(body={"_meta": {"totalPages": 1}, "archives": []}))
    signed_in(ercot).listed("NP6-86-CD", "archive", pd.Timestamp("2026-12-01"), pd.Timestamp("2026-12-27 01:00"))
    assert ercot.asked[0][2]["params"] == {"page": 1, "size": 1000, "postDatetimeFrom": "2026-12-01T00:00:00", "postDatetimeTo": "2026-12-27T01:00:00"}


def test_requests_are_spaced_to_stay_under_ercots_limit():
    now, waits = [0.0], []
    ercot = Ercot(*[Reply(body={"_meta": {"totalPages": 1}, "archives": []}) for _ in range(3)])
    a = archive.Archive({"ERCOT_USERNAME": USER, "ERCOT_PASSWORD": PASSWORD, "ERCOT_SUBSCRIPTION_KEY": KEY}, send=ercot,
                        wait=lambda s: (waits.append(s), now.__setitem__(0, now[0] + s)), clock=lambda: now[0])
    for _ in range(3):
        a.listed("NP6-86-CD", "archive")
    assert len(waits) == 2 and all(w >= 60 / 30 for w in waits)


def test_a_token_is_used_again_until_it_is_old_and_replaced_when_ercot_turns_it_down():
    now = [0.0]
    ok = lambda: Reply(body={"_meta": {"totalPages": 1}, "archives": []})            # noqa: E731
    ercot = Ercot(ok(), ok(), ok(), Reply(401, {"message": "Unauthorized"}), ok())
    a = signed_in(ercot, clock=lambda: now[0])
    a.listed("NP6-86-CD", "archive"), a.listed("NP6-86-CD", "archive")
    assert ercot.tokens == 1
    now[0] = 3500.0                                     # a token lasts an hour
    a.listed("NP6-86-CD", "archive")
    assert ercot.tokens == 2
    a.listed("NP6-86-CD", "archive")                    # turned down once, then asked again with a new one
    assert ercot.tokens == 3 and ercot.asked[-1][2]["headers"]["Authorization"] == "Bearer token3"


def test_too_many_requests_and_a_short_outage_are_waited_out():
    waits = []
    ercot = Ercot(Reply(429, {"error_message": "Too Many Requests"}), Reply(503, {}), Reply(body={"_meta": {"totalPages": 1}, "archives": []}))
    assert signed_in(ercot, waits=waits).listed("NP6-86-CD", "archive") == []
    assert len(ercot.asked) == 3 and sum(waits) >= 60


@pytest.mark.parametrize("status, body, said", [
    (401, {"message": f"Access denied due to invalid subscription key {KEY}."}, "ERCOT_SUBSCRIPTION_KEY"),
    (401, {"message": "Unauthorized. Access token is missing or invalid."}, "did not accept the token"),
    (403, {"message": f"Blocked {USER}"}, "outside the United States"),
    (404, {"message": "no such product"}, "404")])
def test_a_refusal_says_what_to_check_and_repeats_nothing_secret(status, body, said):
    ercot = Ercot(*[Reply(status, body) for _ in range(3)])
    with pytest.raises(archive.Refused) as told:
        signed_in(ercot).listed("NP6-86-CD", "archive")
    assert said in str(told.value) and not any(secret in str(told.value) for secret in (USER, PASSWORD, KEY))


def test_a_sign_in_turned_down_says_so_without_the_password():
    answer = Reply(400, {"error": "access_denied", "error_description": f"AADB2C90225: The username or password provided in the request are invalid. {USER} {PASSWORD}"})
    with pytest.raises(archive.Refused) as told:
        signed_in(lambda method, url, **sent: answer).listed("NP6-86-CD", "archive")
    text = str(told.value)
    assert "AADB2C90225" in text and "ERCOT_USERNAME" in text and "ERCOT_PASSWORD" in text and USER not in text and PASSWORD not in text


def test_the_survey_says_how_far_back_each_report_goes():
    files = lambda key, *names: Reply(body={"_meta": {"totalPages": 1, "totalRecords": len(names)}, key: [            # noqa: E731
        {"docId": i, "friendlyName": n, "postDatetime": f"{n[-6:-2]}-{n[-2:]}-02T01:00:00"} for i, n in enumerate(names)]})
    ercot = Ercot(files("bundles", "A_202101", "A_202102"), files("bundles"))
    told = []
    archive.survey(signed_in(ercot), {"NP6-86-CD": "line costs", "NP1-346-ER": "plant outages"}, log=told.append)
    assert told == ["NP6-86-CD, line costs: 2 monthly files, posted January 2, 2021 to February 2, 2021", "NP1-346-ER, plant outages: no monthly files"]


def test_nothing_that_runs_every_day_reads_the_account():
    code = ("import sys, ppf.live, ppf.causes_live, ppf.yesterday, ppf.sitebuild, ppf.facts, ppf.readme, ppf.ingest.daily, ppf.ingest.ercot_reports; "
            "print('ppf.ingest.ercot_archive' in sys.modules)")
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip() == "False"
