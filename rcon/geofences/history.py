"""Lease-owned checkpoints for offence progress, never live position evidence."""

import math
import time
import uuid

from redis.exceptions import WatchError

from rcon.geofences.models import ActionClaim, fingerprint


class OffenceStore:
    def __init__(self, redis, prefix, lock_key, token, *, clock=time.time):
        self.redis, self.lock_key, self.token = redis, lock_key, token
        self.clock = clock
        self.key = f"{prefix}:offences"

    def load(self, engine):
        value = self.redis.get(self.key)
        if value is not None:
            engine.restore(value)

    def save(self, engine):
        document = engine.checkpoint()
        ttl = max(
            [600]
            + [r.retention_seconds for r in engine.records.values()]
            + [c.until - self.clock() for c in engine.last_punish.values()]
        )
        with self.redis.pipeline() as pipe:
            try:
                pipe.watch(self.lock_key)
                if pipe.get(self.lock_key) not in (self.token, self.token.encode()):
                    return False
                pipe.multi()
                pipe.set(self.key, document, ex=math.ceil(ttl))
                pipe.execute()
                return True
            except WatchError:
                return False

    def claim_action(self, player_id, life, round_id, *, now):
        key = f"{self.key}:action:{round_id}:{fingerprint(player_id)}"
        with self.redis.pipeline() as pipe:
            try:
                pipe.watch(self.lock_key, key)
                if pipe.get(self.lock_key) not in (self.token, self.token.encode()):
                    return None
                raw = pipe.get(key)
                if raw:
                    current = ActionClaim.model_validate_json(raw)
                    if now < current.until and life <= current.life:
                        return None
                claim = ActionClaim(token=uuid.uuid4().hex, life=life, until=now + 60)
                pipe.multi()
                pipe.set(key, claim.model_dump_json(), ex=60)
                pipe.execute()
                return key, claim
            except WatchError:
                return None

    def finish_action(self, key, claim, *, now, delay):
        with self.redis.pipeline() as pipe:
            try:
                pipe.watch(self.lock_key, key)
                if pipe.get(self.lock_key) not in (self.token, self.token.encode()):
                    return False
                raw = pipe.get(key)
                if raw and ActionClaim.model_validate_json(raw).token == claim.token:
                    pipe.multi()
                    pipe.set(
                        key,
                        claim.model_copy(
                            update={"until": now + delay}
                        ).model_dump_json(),
                        ex=math.ceil(delay),
                    )
                    pipe.execute()
                    return True
            except WatchError:
                pass
        return False
