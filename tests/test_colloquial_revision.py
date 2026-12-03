from typecase.face_impressions.service import head
from typecase.glyph_variants.service import prepare
from typecase.primitives import Problem, RequestFrame
from tests import Workspace


LEGACY_TERM = 'legacy-word'

# 第 1 版词表：旧俗称当时是正常入口。
FIRST_ALIASES = [
    {'term': '老宝字', 'target': '宝 异体', 'priority': 5},
    {'term': LEGACY_TERM, 'target': '宝 异体', 'priority': 5},
]
# 俗称修订：新词立即服务新检索；旧词仅为在途借用单保留（sunset）。
REVISION = [
    {'term': 'fresh-word', 'target': '宝 异体 复核', 'priority': 7},
    {'term': LEGACY_TERM, 'target': '宝 异体', 'priority': 5, 'sunset': True},
]
FRESH_TERM = 'fresh-word'


class TestColloquialRevision(Workspace):
    def install_first_edition(self):
        self.desk.stage(self.case['feed'])
        return self.desk.release({'batch': self.case['feed']['batch'], 'expected': 0,
                                  'aliases': FIRST_ALIASES, 'at': self.at})

    def frame(self, query=None, request='slip-1', at=None, follows=None):
        body = {**self.case['normal'], 'request': request,
                'at': self.at if at is None else at}
        if query is not None:
            body['query'] = query
        if follows is not None:
            body['follows'] = follows
        return RequestFrame.read(body, self.reader)

    def publish_revision(self, aliases=None, expected=1, at=None):
        return self.desk.release({'expected': expected,
                                  'aliases': aliases if aliases is not None else REVISION,
                                  'at': self.at if at is None else at})

    def reserve(self, request_id, opens=None, closes=None, at=None):
        opens = self.at if opens is None else opens
        return self.desk.update({'event': 'loan-' + request_id, 'kind': 'reservation',
                                 'target': 'desk-a', 'revision': 1,
                                 'at': self.at if at is None else at,
                                 'data': {'request': request_id,
                                          'opens': opens,
                                          'closes': self.at + 300 if closes is None else closes}})

    # ---- 发布语义 -------------------------------------------------------

    def test_sunset_alias_is_persisted_and_excluded_from_fresh_search(self):
        self.install_first_edition()
        self.reserve('legacy-slip')
        self.publish_revision()
        with self.desk.store.transaction() as tx:
            edition = head(tx)
        legacy = next(entry for entry in edition.aliases if entry['term'] == LEGACY_TERM)
        self.assertTrue(legacy['sunset'])
        # 全新检索：旧词不再参与改写，新词立即生效。
        fresh = prepare(self.frame(query='借 ' + LEGACY_TERM, request='fresh-1'), edition)
        self.assertEqual(fresh.rewrites, ())
        self.assertIn(LEGACY_TERM, fresh.positive)
        renamed = prepare(self.frame(query='借 ' + FRESH_TERM, request='fresh-2'), edition)
        self.assertEqual([span.replacement for span in renamed.rewrites], ['宝 异体 复核'])

    def test_legacy_alias_still_expands_for_the_in_flight_ticket(self):
        self.install_first_edition()
        self.reserve('legacy-slip')
        self.publish_revision()
        with self.desk.store.transaction() as tx:
            edition = head(tx)
        terms = prepare(self.frame(query='借 ' + LEGACY_TERM, request='legacy-slip'), edition,
                        legacy_requests={'legacy-slip'})
        self.assertEqual([span.replacement for span in terms.rewrites], ['宝 异体'])

    def test_legacy_alias_never_expands_for_another_ticket(self):
        self.install_first_edition()
        self.reserve('legacy-slip')
        self.publish_revision()
        with self.desk.store.transaction() as tx:
            edition = head(tx)
        terms = prepare(self.frame(query='借 ' + LEGACY_TERM, request='somebody-else'), edition,
                        legacy_requests={'legacy-slip'})
        self.assertEqual(terms.rewrites, ())

    def test_sunset_alias_without_in_flight_ticket_is_retired_not_kept(self):
        self.install_first_edition()
        self.publish_revision()
        with self.desk.store.transaction() as tx:
            edition = head(tx)
        self.assertFalse(any(entry['term'] == LEGACY_TERM for entry in edition.aliases))
        self.assertIn(LEGACY_TERM + ':any', edition.alias_tombstones)
        # 退役后普通检索彻底召回不到旧词。
        terms = prepare(self.frame(query='借 ' + LEGACY_TERM, request='fresh-3'), edition)
        self.assertEqual(terms.rewrites, ())

    def test_retired_alias_cannot_be_revived_by_a_later_publication(self):
        self.install_first_edition()
        self.publish_revision()  # 无在途 -> 旧词退役
        with self.assertRaisesRegex(Problem, 'ALIAS_RETIRED'):
            self.publish_revision(
                aliases=[{'term': LEGACY_TERM, 'target': '宝 异体'}], expected=2)

    def test_sunset_request_on_a_word_that_was_never_published_is_rejected(self):
        self.install_first_edition()
        forged = [{'term': '凭空旧词', 'target': '宝 异体', 'sunset': True}]
        with self.assertRaisesRegex(Problem, 'ALIAS_SUNSET_WITHOUT_HISTORY'):
            self.publish_revision(aliases=forged)

    def test_sunset_request_with_changed_binding_is_rejected(self):
        self.install_first_edition()
        forged = [{'term': LEGACY_TERM, 'target': '宝 异体 别的抽屉', 'sunset': True}]
        with self.assertRaisesRegex(Problem, 'ALIAS_SUNSET_BINDING_CHANGED'):
            self.publish_revision(aliases=forged)

    def test_expired_alias_cannot_be_revived(self):
        self.install_first_edition()
        expired = [{'term': LEGACY_TERM, 'target': '宝 异体',
                    'from': 0, 'until': self.at - 10}]
        with self.assertRaisesRegex(Problem, 'ALIAS_WINDOW_EXPIRED'):
            self.publish_revision(aliases=expired)

    # ---- 端到端：借用单再查与抽屉失效 -----------------------------------

    def test_recheck_of_in_flight_ticket_returns_original_drawer(self):
        self.install_first_edition()
        # 预约窗口落在查询窗口之后（不占用本次借用），但证明该单据仍在途。
        self.reserve('legacy-slip', self.at + 2000, self.at + 2500)
        before = self.desk.lookup(
            {**self.case['normal'], 'request': 'legacy-slip',
             'query': '借 ' + LEGACY_TERM}, self.reader)
        self.assertEqual(before['rows'][0]['details']['drawer'], 'N-08')
        # 只发布词表修订（业务目录不动）：旧词转 sunset，仍绑定原抽屉。
        self.desk.release({'expected': 1, 'aliases': REVISION, 'at': self.at + 150})
        later_facts = {**self.case['normal']['facts'],
                       'opens': self.at + 160, 'closes': self.at + 250}
        replay = self.desk.lookup(
            {**self.case['normal'], 'request': 'legacy-slip', 'at': self.at + 160,
             'query': '借 ' + LEGACY_TERM, 'facts': later_facts},
            self.reader)
        self.assertEqual([row['key'] for row in replay['rows']], ['desk-a'])
        self.assertEqual(replay['rows'][0]['details']['drawer'], 'N-08')
        # 全新检索拿不到旧词召回（独立请求键，不挂靠在途单）。
        fresh = self.desk.lookup(
            {**self.case['normal'], 'request': 'fresh-reader-4',
             'query': '借 ' + LEGACY_TERM,
             'at': self.at + 160, 'facts': later_facts}, self.reader)
        self.assertEqual(fresh['rows'], [])

    def test_recheck_drops_ticket_when_original_drawer_is_withdrawn(self):
        self.install_first_edition()
        self.reserve('legacy-slip', self.at + 2000, self.at + 2500)
        self.desk.lookup(
            {**self.case['normal'], 'request': 'legacy-slip',
             'query': '借 ' + LEGACY_TERM}, self.reader)
        # 以当前修订号撤下 desk-a（原抽屉 N-08 的字模）并发布新词表。
        self.desk.stage({'batch': 'pull-desk-a',
                         'rows': [{'key': 'desk-a', 'revision': 2, 'withdraw': True}]})
        self.desk.release({'expected': 1, 'batch': 'pull-desk-a',
                           'aliases': [{'term': FRESH_TERM, 'target': '宝 异体 复核'}],
                           'at': self.at + 120})
        replay = self.desk.lookup(
            {**self.case['normal'], 'request': 'legacy-slip', 'at': self.at,
             'query': '借 ' + LEGACY_TERM},
            self.reader)
        # 旧单再查不得继续指向已撤下的位置：没有任何 N-08 结果。
        self.assertEqual(replay['rows'], [])
        self.assertTrue(
            all(row['details']['drawer'] != 'N-08' for row in replay['rows']))

    def test_replay_is_recomputed_not_served_from_cache(self):
        self.install_first_edition()
        first = self.desk.lookup(
            {**self.case['normal'], 'request': 'legacy-slip',
             'query': '借 ' + LEGACY_TERM}, self.reader)
        self.assertEqual(first['versions']['terms'], 1)
        self.desk.stage(self.case['delta'])
        self.desk.release({'expected': 1, 'batch': self.case['delta']['batch'],
                           'aliases': self.case['aliases_next'], 'at': self.at + 150})
        replay = self.desk.lookup(
            {**self.case['normal'], 'request': 'legacy-slip', 'at': self.at + 160,
             'query': '借 ' + LEGACY_TERM},
            self.reader)
        # 同一 request 键再查时，结果绑定到当前版号而不是旧缓存。
        self.assertEqual(replay['versions']['terms'], 2)
        self.assertEqual(replay['edition'], 2)

    def test_settled_ticket_lets_legacy_word_retire_on_next_publication(self):
        self.install_first_edition()
        self.reserve('legacy-slip', closes=self.at + 100)
        self.publish_revision(at=self.at + 50)
        with self.desk.store.transaction() as tx:
            self.assertTrue(
                any(entry['term'] == LEGACY_TERM for entry in head(tx).aliases))
        # 借用窗口结清（closes 已过），再次发布时旧词应退出。
        later = self.publish_revision(expected=2, at=self.at + 200)
        self.assertEqual(later['edition'], 3)
        with self.desk.store.transaction() as tx:
            edition = head(tx)
        self.assertFalse(any(entry['term'] == LEGACY_TERM for entry in edition.aliases))
        self.assertIn(LEGACY_TERM + ':any', edition.alias_tombstones)

    def test_rollback_keeps_alias_retirement_tombstone(self):
        self.install_first_edition()
        self.publish_revision()  # 旧词退役
        self.desk.restore({'expected': 2, 'target': 1, 'at': self.at + 220})
        with self.desk.store.transaction() as tx:
            edition = head(tx)
        self.assertIn(LEGACY_TERM + ':any', edition.alias_tombstones)
        # 回滚后仍不得复活。
        with self.assertRaisesRegex(Problem, 'ALIAS_RETIRED'):
            self.desk.release({'expected': 3,
                               'aliases': [{'term': LEGACY_TERM, 'target': '宝 异体'}]})

    def test_revision_publication_reports_legacy_word_disposition(self):
        self.install_first_edition()
        self.reserve('legacy-slip', closes=self.at + 100)
        receipt = self.publish_revision(at=self.at + 50)
        self.assertIn('alias_changes', receipt)
        report = {item['term']: item for item in receipt['alias_changes']}
        self.assertEqual(report[LEGACY_TERM]['status'], 'sunset')
        self.assertEqual(report[FRESH_TERM]['status'], 'added')
        # 借用窗口结清后再次发布：旧词直接退役。
        other = self.desk.release({
            'expected': 2,
            'aliases': [{'term': FRESH_TERM, 'target': '宝 异体 复核', 'priority': 7},
                        {'term': LEGACY_TERM, 'target': '宝 异体', 'priority': 5,
                         'sunset': True}],
            'at': self.at + 200})
        self.assertEqual(other['edition'], 3)
        disposition = {item['term']: item for item in other['alias_changes']}
        self.assertEqual(disposition[LEGACY_TERM]['status'], 'retired')
