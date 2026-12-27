"""Verify each released source before reconstructing the preceding paper-account views."""
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COUNT = (
    'models/decision_source_surface_review_20261111_top1_count.json',
    '0302825dc8521964abfc5ce6242f7d61662546b60a5a41e28c3a54129c7754db',
    '03a04ed7cad7f7cc98c033d506eb66cf1633e908',
    'b8a581c5c37ce7ba6828afeb9237d59ac1c1369e',
)
SUSPENSION_REFERENCES = (
    'models/decision_source_surface_review_20261111_suspension_references.json',
    '33dcb86aa0492afac33066891cc7d3567d747c2474d42a521d7c0def67c6c199',
    '4dd9659925f9437bca6eb5094cc18a331d4c5bc6',
    None,
)
RATE = (
    'models/decision_source_surface_review_20261111_top1_rate.json',
    'ce1f457c250e7f087a5bf41b0b83992c94f9e101b6e67e339b1a891311ce6155',
    '79d13a671c64580c246cd8ffdf387efcb0587c70',
    '99c03deaf96080620cad86b222781216a7fccd16',
)


def _read(release):
    target = ROOT / release[0]
    assert not target.is_symlink()
    return target.read_bytes()


@lru_cache(maxsize=8)
def _parse(raw, release):
    _, expected_sha, base_commit, base_tree = release
    assert sha256(raw).hexdigest() == expected_sha
    doc = json.loads(raw)
    assert doc['base_commit'] == base_commit and doc.get('base_tree') == base_tree
    assert doc['schema_version'] == 'dc20_reviewed_source_delta_v1'
    return doc['files']


def files():
    return _parse(_read(COUNT), COUNT)


def rate_files():
    return _parse(_read(RATE), RATE)


@lru_cache(maxsize=8)
def _paths(release):
    return frozenset(_parse(_read(release), release))


@lru_cache(maxsize=100)
def _restore(path, raw, review_raw, release):
    item = _parse(review_raw, release)[path]
    assert sha256(raw).hexdigest() == item['sha256'], path
    text = raw.decode('utf-8')
    end = len(text)
    for start, length, original in reversed(item['inverse']):
        assert 0 <= start <= start + length <= end
        text = text[:start] + original + text[start + length:]
        end = start
    prior = text.encode('utf-8')
    assert sha256(prior).hexdigest() == item['base_sha256'], path
    return prior


MONTH = (
    'models/decision_source_surface_review_20261112_monthly_trades.json',
    'a49f49019d61f12c902617e17822f4245d1b7142f66afbf489172dac8fe93ccf',
    'd078093686c87cfb5ce60caa145ddd74af2ceedb',
    '48ac969b04fea90040748e745657b70597f29256',
)


LATE_RESEARCH_UI = (
    'models/decision_source_surface_review_20261120_late_research_ui.json',
    '5e3453f90ad11453bc6d6984b7b4fb4f3bafb4f27906f10940376a66972a13b2',
    'cdb4492dc9b5d1a8d19622e810ecb7e9bb24ef7d',
    'a2e99e81bee2305795c6e1cde65569fc87bfc471',
)


def late_files():
    return _parse(_read(LATE_RESEARCH_UI), LATE_RESEARCH_UI)


LIST_DETAIL_UI = (
    'models/decision_source_surface_review_20261120_list_detail_ui.json',
    '6b38fd22509ff8e7e2f3de45c157fd91dbf226a9fd69024762aed16bc83d8b80',
    '5632192b9731983b7004c1b731169631929208dd',
    '41702eb10bf88f8e92a1c1d2f5eab82e93e3987a',
)


def detail_files():
    return _parse(_read(LIST_DETAIL_UI), LIST_DETAIL_UI)


PAGES_TRANSPORT = (
    'models/decision_source_surface_review_20261124_pages_transport.json',
    '370709a8284f81a2d41a32a9de03e86136e6c737ff8b0f74d55731059f2c29ee',
    '67298094f1bf58536b1f93a743ff18d6c872ef62',
    'f2a712a5d10df690b5fcddbe64680c596ea77d55',
)


def pages_files():
    return _parse(_read(PAGES_TRANSPORT), PAGES_TRANSPORT)


PAGES_READINESS = ('models/decision_source_surface_review_20261124_pages_readiness.json', 'f71ee51021e86201943a47a3baf0cdb774d7560f3394cc048096a2dad7a4d68c', '1de88584a6cbbb6aff64078b152b7f7075b9d6ed', '3c6bbea7d5f5da896f4c0706e58df7c0ebb5fc34')


def readiness_files():
    return _parse(_read(PAGES_READINESS), PAGES_READINESS)


CANDIDATE_PAGES_HANDOFF = (
    'models/decision_source_surface_review_20261125_candidate_pages_handoff.json',
    '146083b94b690efa7808bc0fc3730ed7946bf4afefe2b31b53b2b46e8bae77c3',
    'db6b1bcfdb7cdb8b83ba0e132439846b1f649d70',
    'da85f0257013237197814be9c9d372ec1dfcbad3',
)


PROFIT_DELIVERY_FOLLOWUP = (
    'models/decision_source_surface_review_20261125_profit_delivery_followup.json',
    '4cd1a7d5b1f2f296efe88b442a112ec09ddc8dbfd073bfd7476aac161aebdef8',
    '71724999e864b4ee25cce6eddcf2b99542d84b31',
    'c55ce74f65508031afcc94620441f1a1bdd7db86',
)


RANK_LEDGER = (
    'models/decision_source_surface_review_20261125_rank_ledger.json',
    '7ce1ff2b0ecc98e5ba0e5c03ac9bbd0a8cf0953a4b880a050a131c10d0027eaf',
    '468f7ef84d8f0c4d183a15e57d70bd96f528b306',
    '1a224fc591afeab522b15ca15dcab63fb5a160ee',
)


RANK_LEDGER_REHEARSAL = (
    'models/decision_source_surface_review_20261125_rank_ledger_rehearsal.json',
    'c7d4106feffa7e7d9c435fed5f3c8bc5e882bef06af890271887b84bc0f7549a',
    '3106fa77046c434642db6a5f3830095a0ae401e5',
    '8c66304c90c947ca5a74004e482891fb62cd8590',
)


def before_rank_ledger(path, raw):
    raw = before_path_queries(path, raw)
    if path in _paths(RANK_LEDGER_REHEARSAL):
        raw = _restore(path, raw, _read(RANK_LEDGER_REHEARSAL), RANK_LEDGER_REHEARSAL)
    if path not in _paths(RANK_LEDGER):
        return raw
    return _restore(path, raw, _read(RANK_LEDGER), RANK_LEDGER)


PATH_QUERIES = ('models/decision_source_surface_review_20261211_path_queries.json', '9755fdab37ece2e60e58a160e280a82c14c1e8162b0217919f6d1edc902669da', '38bdf88238effb3ed2bbf039ce38326603bd5177', '7f7a32cea4f041545ad1f13603bcd0d05ea6eca5')


RC25_RELEASE = (
    'models/decision_source_surface_review_20261214_rc25.json',
    '985ce5c007abb1440a5c32d2e9c88ac307f21162fed7254959b75442a9f9efad',
    '5a5d719c0c06fd7d824428b212df6cae37d6d260',
    '210957a7f34ba150e308e03a10ceca2c74238761',
)


COMPACT_DATES = (
    'models/decision_source_surface_review_20261214_compact_dates.json',
    '5b1290f1732a0e1f12c2e7c1d281fd3bcfdc923f7a7fbb60b72c030f9cec7b78',
    'a334df1bb82044e3f1207b64e9830d682e0432d2',
    '10e87f9210f34d537d4182dfb58f7679dee22ef7',
)


PAGES_QUEUE = (
    'models/decision_source_surface_review_20261214_pages_queue.json',
    '98b28febe401497afb4e921ae670a47a15fa99bbd0b39f2d5f1560ff8e524418',
    'fbf9a5375c772741e4fea1c4becc55898333a6c5',
    'f980351312c619c9b8e0af6f4e232006a0917169',
)


PUBLISHER_REBUILD = (
    'models/decision_source_surface_review_20261215_publisher_rebuild.json',
    '825ac46441909e1627943db858c417288b294788e20e079cec26a802d7f01400',
    'cbb6df2b076b0322f3566405be59668989eeabec',
    'ab9b2d8309c525b6c01aea01dfc98a92433cc368',
)


RANK_BUDGET = (
    'models/decision_source_surface_review_20261216_rank_budget.json',
    '85508064496a5f09b0bbda3cccc9113882c44041aa98382a5835b9e038d29a61',
    'd5310fda40c89b64d9846ae2005adb202ead2901',
    'b29928e89d9ea60a859707dbdf71df479f62027d',
)


STUDY_REHEARSAL = (
    'models/decision_source_surface_review_20261217_study_rehearsal.json',
    'ed6b23b9d124ecce8ad392930feb52ce94eb4a88d706b11e2f949c79778b5e70',
    '570c0df51c3703a571d1c4633cf6ba976443bca7',
    '28fa577ba8d1998943b81b28d37ce5b850fc299c',
)


SCHEDULE = (
    'models/decision_source_surface_review_20261222_schedule.json',
    '7bb45152c760eca355e115f91fc5cd2605acc2b7af5d50e913aadc514ea6cd7f',
    '837b3ebc655bbb21fb27c194efa824f16ed8e05c',
    '5bfc0a5c635c0988967b03fa9a7fb3d7f70952e8',
)


CALENDAR = (
    'models/decision_source_surface_review_20261227_calendar.json',
    '5f79b148138701a7725e950043235361b67ababa23397950c44496aceaec8463',
    'f6f6b89561332c9256dd23c0e7b8945aab47d802',
    '01921ab65817a19db062aaf949fd3a8a1025a28d',
)


def before_calendar(path, raw):
    if path not in _paths(CALENDAR):
        return raw
    return _restore(path, raw, _read(CALENDAR), CALENDAR)


def before_schedule(path, raw):
    raw = before_calendar(path, raw)
    if path not in _paths(SCHEDULE):
        return raw
    return _restore(path, raw, _read(SCHEDULE), SCHEDULE)


def before_rank_budget(path, raw):
    raw = before_schedule(path, raw)
    if path in _paths(STUDY_REHEARSAL):
        raw = _restore(path, raw, _read(STUDY_REHEARSAL), STUDY_REHEARSAL)
    if path not in _paths(RANK_BUDGET):
        return raw
    return _restore(path, raw, _read(RANK_BUDGET), RANK_BUDGET)


def before_publisher_rebuild(path, raw):
    raw = before_rank_budget(path, raw)
    if path not in _paths(PUBLISHER_REBUILD):
        return raw
    return _restore(path, raw, _read(PUBLISHER_REBUILD), PUBLISHER_REBUILD)


def before_pages_queue(path, raw):
    raw = before_publisher_rebuild(path, raw)
    if path not in _paths(PAGES_QUEUE):
        return raw
    return _restore(path, raw, _read(PAGES_QUEUE), PAGES_QUEUE)


def before_compact_dates(path, raw):
    raw = before_pages_queue(path, raw)
    if path not in _paths(COMPACT_DATES):
        return raw
    return _restore(path, raw, _read(COMPACT_DATES), COMPACT_DATES)


def before_rc25(path, raw):
    raw = before_compact_dates(path, raw)
    if path not in _paths(RC25_RELEASE):
        return raw
    return _restore(path, raw, _read(RC25_RELEASE), RC25_RELEASE)


def before_path_queries(path, raw):
    raw = before_rc25(path, raw)
    if path not in _paths(PATH_QUERIES):
        return raw
    return _restore(path, raw, _read(PATH_QUERIES), PATH_QUERIES)


def before_candidate_pages_handoff(path, raw):
    raw = before_rank_ledger(path, raw)
    if path in _paths(PROFIT_DELIVERY_FOLLOWUP):
        raw = _restore(path, raw, _read(PROFIT_DELIVERY_FOLLOWUP), PROFIT_DELIVERY_FOLLOWUP)
    if path not in _paths(CANDIDATE_PAGES_HANDOFF):
        return raw
    return _restore(path, raw, _read(CANDIDATE_PAGES_HANDOFF), CANDIDATE_PAGES_HANDOFF)


def before_readiness(path, raw):
    raw = before_candidate_pages_handoff(path, raw)
    if path not in _paths(PAGES_READINESS):
        return raw
    return _restore(path, raw, _read(PAGES_READINESS), PAGES_READINESS)


def before_pages(path, raw):
    raw = before_readiness(path, raw)
    if path not in _paths(PAGES_TRANSPORT):
        return raw
    return _restore(path, raw, _read(PAGES_TRANSPORT), PAGES_TRANSPORT)


def before_detail(path, raw):
    raw = before_pages(path, raw)
    if path not in _paths(LIST_DETAIL_UI):
        return raw
    return _restore(path, raw, _read(LIST_DETAIL_UI), LIST_DETAIL_UI)


def before_late(path, raw):
    raw = before_detail(path, raw)
    if path not in _paths(LATE_RESEARCH_UI):
        return raw
    return _restore(path, raw, _read(LATE_RESEARCH_UI), LATE_RESEARCH_UI)


def before_rate(path, raw):
    raw = before_late(path, raw)
    if path in _paths(MONTH):
        raw = _restore(path, raw, _read(MONTH), MONTH)
    if path not in _paths(RATE):
        return raw
    return _restore(path, raw, _read(RATE), RATE)


def before_count(path, raw):
    raw = before_rate(path, raw)
    if path in _paths(SUSPENSION_REFERENCES):
        raw = _restore(path, raw, _read(SUSPENSION_REFERENCES), SUSPENSION_REFERENCES)
    if path not in _paths(COUNT):
        return raw
    return _restore(path, raw, _read(COUNT), COUNT)
