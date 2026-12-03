from .matrix_register import service as intake
from .face_impressions import service as versions
from .glyph_variants import service as language
from .drawer_locator import service as finder
from .orientation_check import service as review
from .loan_desk_events import service as signals
from .loan_desk_events.fold import open_reservation_requests
from .loan_ticket import service as results
from .domain import MARKET, FIELD_RULES
from .primitives import Principal, Problem, RequestFrame, integer, key, moment, record, vector
from .store import Store


class Desk:
    def __init__(self, db):
        self.store = Store(db)

    def stage(self, feed):
        with self.store.transaction(write=True) as transaction:
            receipt = intake.register(transaction,feed,FIELD_RULES,MARKET)
        return receipt

    def publish_source(self, tx, feed):
        reference = feed.get('batch')
        if reference is not None:
            validated = key(reference,'batch')
            return validated,intake.get(tx,validated)['rows']
        if 'aliases' in feed:
            return 'dictionary',[]
        raise Problem('RELEASE_HAS_NO_SOURCE')

    def release(self, feed):
        submitted = moment(feed.get('at'))
        with self.store.transaction(write=True) as transaction:
            origin, edits = self.publish_source(transaction,feed)
            return versions.release(transaction,feed.get('expected'),edits,feed.get('aliases'),origin,submitted)

    def restore(self, recovery):
        with self.store.transaction(write=True) as journal:
            return versions.restore(journal,recovery.get('expected'),recovery.get('target'),moment(recovery.get('at')))

    def update(self, details):
        with self.store.transaction(write=True) as ledger:
            current = versions.head(ledger)
            return signals.write(ledger,details,current)

    def lookup(self, body, caller):
        return self.lookup_many({'queries':[body]},caller)['decisions'][0]

    def lookup_many(self, body, caller):
        data = vector(body.get('queries'),'queries',24)
        role_key = ':'.join((caller.market,caller.role,caller.name))
        with self.store.transaction(write=True) as journal:
            edition = versions.head(journal)
            # Only tickets with an open reservation may keep using sunset terms.
            in_flight = open_reservation_requests(journal, max(moment(each.get('at')) for each in data))
            scenarios = [RequestFrame.read(record(entry,'query'),caller) for entry in data]
            response = []
            for message,scenario in zip(data,scenarios,strict=True):
                if scenario.follows is not None and caller.name == 'anonymous':
                    raise Problem('CONVERSATION_REQUIRES_IDENTITY',status=401)
                # The idempotency guard still rejects conflicting inputs, but a
                # re-check is always recomputed so it never returns a drawer
                # that has since been withdrawn or moved.
                _, mark = results.guard(journal,role_key,scenario.request,message)
                thread = results.previous(journal,role_key,scenario.follows)
                requested = language.prepare(scenario,edition,thread,legacy_requests=in_flight)
                market = signals.snapshot(journal,edition,scenario.at)
                listing = finder.retrieve(requested,edition,scenario,market)
                vetted = review.decide(listing,market,scenario,requested)
                response.append(results.issue(journal,None,role_key,mark,scenario,requested,listing,vetted))
            return {'edition':edition.number,'decisions':response}

    def bootstrap(self, plan):
        with self.store.transaction(write=True) as con:
            latest = versions.head(con)
            if latest.number:
                raise Problem('BOOTSTRAP_REQUIRES_EMPTY_DESK',status=409)
            accepted = intake.register(con,plan['feed'],FIELD_RULES,MARKET)
            edition = versions.release(con,0,intake.get(con,accepted['batch'])['rows'],plan['aliases'],accepted['batch'],plan['at'])
            current = versions.head(con)
            applied = [signals.write(con,event,current) for event in plan['before']]
            return {'import':accepted,'release':edition,'signals':applied}

    def inspect(self):
        with self.store.transaction() as journal:
            state = versions.head(journal)
            package = {'edition':state.number,'stamp':state.stamp,'history':versions.history(journal,40)}
            return package | {'current_records':len(state.rows),'dictionary_entries':len(state.aliases),
                              'remembered_withdrawals':len(state.tombstones),'traffic':results.reconcile(journal)}

    def health(self):
        return self.store.healthy()


def principal(role, identity=None):
    return Principal(identity or 'local-console',role,MARKET)
