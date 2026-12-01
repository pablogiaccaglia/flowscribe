"""Dictation: turn speech into text through Wispr Flow's transcription stream.

`Dictation.transcribe_file` reads any audio or video file, cuts it at pauses into pieces of at most four
minutes (see `flowscribe.audio`), sends each piece as one stream and joins the texts. Each piece is checked
against the server's own report of how much audio it received and transcribed, so a piece the server cut
short is flagged rather than silently lost. `Dictation.live` streams audio as it is produced, for example
from a microphone.

Every request carries the account's settings, as the desktop app's do: languages, personal dictionary,
replacements and snippets, writing style and cleanup level (see `flowscribe.account.settings`). Any of
them can be overridden per call with `DictationOptions`.
"""

from __future__ import annotations

import json
import queue
import re
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

from flowscribe import __version__, audio
from flowscribe.account.settings import DictationSettings, load_settings
from flowscribe.auth import Credentials
from flowscribe.errors import AuthError, FlowError, ProtocolError
from flowscribe.proto import flow_api_pb2 as pb
from flowscribe.transport.grpc import TRANSIENT, GrpcTarget, TranscriptionChannel
from flowscribe.transport.rest import RestClient

BATCH_PACKETS = 25  # one second of audio per request, as the prototype measured to work
DEFAULT_PIECE_SECONDS = 240.0
EDITING = {
    "verbatim": pb.EDITING_STRENGTH_VERBATIM,
    "light": pb.EDITING_STRENGTH_LIGHT,
    "medium": pb.EDITING_STRENGTH_MEDIUM,
    "heavy": pb.EDITING_STRENGTH_HEAVY,
}
# The app's cleanup setting maps to the server's editing strength this way.
CLEANUP_TO_EDITING = {"high": "medium", "medium": "light"}
STYLES = {
    "formal": pb.WRITING_STYLE_FORMAL,
    "casual": pb.WRITING_STYLE_CASUAL,
    "very_casual": pb.WRITING_STYLE_VERY_CASUAL,
    "excited": pb.WRITING_STYLE_EXCITED,
}
APP_TYPES = {name.removeprefix("APP_TYPE_").lower(): value for name, value in pb.AppType.items()}


def _language_codes() -> dict[str, str]:
    text = resources.files("flowscribe.proto").joinpath("language_codes.json").read_text()
    return json.loads(text)


def language_ids(codes: list[str]) -> list[int]:
    """Turn language codes (`en`, `it`, `engb`, `hien`, ...) or enum names (`ITALIAN`) into enum values."""
    table = _language_codes()
    out: list[int] = []
    for code in codes:
        key = code.strip().lower().replace("-", "").replace("_", "")
        name = table.get(key) or f"LANGUAGE_{code.strip().upper().replace('-', '_')}"
        try:
            value = pb.Language.Value(name)
        except ValueError:
            raise ValueError(
                f"unknown language {code!r}; use a code such as en, it, fr, de, es, engb, "
                f"or see flowscribe/proto/language_codes.json"
            ) from None
        if value not in out:
            out.append(value)
    return out


@dataclass
class TextContext:
    """Text around the cursor, which helps the formatter continue in place."""

    before: str | None = None
    after: str | None = None
    selected: str | None = None
    contents: str | None = None


@dataclass
class DictationOptions:
    """Per-call settings. `None` means: use the account's setting."""

    languages: list[str] | None = None
    formatting: bool = True
    editing: str | None = None  # verbatim, light, medium, heavy
    style: str | None = None  # formal, casual, very_casual, excited
    app_name: str | None = None
    app_type: str | None = None  # other, browser, personal_messaging, work_messaging, email, ...
    url: str | None = None
    text: TextContext | None = None
    screen_text: str | None = None
    extra_words: list[str] = field(default_factory=list)
    use_dictionary: bool = True


@dataclass
class Piece:
    """The result of one stream."""

    start: float
    end: float
    text: str
    raw: str
    formatted: str
    status: str
    model: str
    format_skip_reason: str
    sent_seconds: float
    received_seconds: float
    transcribed_seconds: float
    elapsed: float

    @property
    def covered(self) -> bool:
        """True when the server reports it received and transcribed (nearly) all the audio sent."""
        return max(self.received_seconds, self.transcribed_seconds) >= self.sent_seconds - 2.0


@dataclass
class Transcript:
    text: str
    raw: str
    duration: float
    pieces: list[Piece]
    source: str | None = None

    @property
    def models(self) -> list[str]:
        return sorted({p.model for p in self.pieces if p.model})

    @property
    def warnings(self) -> list[str]:
        out = []
        for i, p in enumerate(self.pieces, 1):
            if not p.covered:
                out.append(
                    f"piece {i} ({p.start:.0f}-{p.end:.0f} s): the server covered "
                    f"{max(p.received_seconds, p.transcribed_seconds):.0f} of {p.sent_seconds:.0f} s"
                )
            if p.status not in ("FORMATTED", "RAW_TRANSCRIPT"):
                out.append(f"piece {i}: status {p.status}")
        return out


class Dictation:
    """Dictation through one account. Usually reached as `Flow().dictation`."""

    def __init__(
        self,
        credentials: Credentials | None = None,
        rest: RestClient | None = None,
        *,
        target: GrpcTarget | None = None,
        settings: DictationSettings | None = None,
        identity: str = "flowscribe",
    ) -> None:
        self.credentials = credentials or Credentials()
        self.rest = rest or RestClient(self.credentials)
        self._target = target
        self._settings = settings
        self.identity = identity
        self._session_id = str(uuid.uuid4())

    @property
    def settings(self) -> DictationSettings:
        if self._settings is None:
            self._settings = load_settings(self.rest)
        return self._settings

    # Building requests ---------------------------------------------------------------------------

    def _client(self) -> pb.Client:
        if self.identity == "app":
            app = self.credentials.account()
            major, minor, patch = (
                int(x) for x in ((app.app_version if app else "") or "1.6.0").split(".")[:3]
            )
            return pb.Client(
                name="Wispr Flow",
                platform=pb.PLATFORM_MACOS,
                version=pb.Version(major=major, minor=minor, patch=patch),
            )
        nums = [int(x) for x in re.findall(r"\d+", __version__)[:3]] + [0, 0, 0]
        return pb.Client(
            name="flowscribe",
            platform=pb.PLATFORM_API,
            version=pb.Version(major=nums[0], minor=nums[1], patch=nums[2]),
        )

    def build_init(self, options: DictationOptions) -> pb.Init:
        s = self.settings
        langs = language_ids(options.languages if options.languages is not None else s.languages)
        editing = options.editing or CLEANUP_TO_EDITING.get(s.cleanup_level.lower(), "verbatim")
        if editing not in EDITING:
            raise ValueError(f"editing must be one of {sorted(EDITING)}")
        style = pb.StyleConfig(general_style=pb.GeneralWritingStyle(), editing_strength=EDITING[editing])
        if s.use_styles and not options.style:
            style.general_style.CopyFrom(
                pb.GeneralWritingStyle(
                    **{
                        k: STYLES.get(str(v).lower(), pb.WRITING_STYLE_UNSPECIFIED)
                        for k, v in s.styles.items()
                        if k in ("other", "personal", "work", "email")
                    }
                )
            )
        if options.style:
            style.override_style = STYLES[options.style]
        words = (s.dictionary if options.use_dictionary else []) + list(options.extra_words)
        prefs = pb.Preferences(
            user=pb.User(first_name=s.first_name[:50], last_name=s.last_name[:50], email=s.email),
            language=langs,
            vocabulary=pb.StaticVocabulary(
                dictionary_personal=words,
                dictionary_personal_starred=s.starred if options.use_dictionary else [],
            ),
            replacements=pb.Replacements(
                replacements_personal=s.replacements if options.use_dictionary else {},
                snippets_personal=s.snippets if options.use_dictionary else {},
            ),
            style_config=style,
        )
        meta = pb.Metadata(
            user_id=s.user_id,
            session_id=self._session_id,
            request_id=str(uuid.uuid4()),
            audio_encoding=pb.AUDIO_ENCODING_WAV,
            environment=pb.ENVIRONMENT_PRODUCTION,
            client=self._client(),
        )
        return pb.Init(metadata=meta, preferences=prefs)

    def build_context(self, options: DictationOptions) -> pb.Context | None:
        if not (options.app_name or options.url or options.text or options.screen_text or options.app_type):
            return None
        ctx = pb.Context(
            app=pb.App(
                name=options.app_name or "",
                url=options.url or "",
                type=APP_TYPES.get((options.app_type or "").lower(), 0),
            )
        )
        if options.text:
            t = options.text
            ctx.textbox.CopyFrom(
                pb.Textbox(
                    **{
                        k: v
                        for k, v in {
                            "contents": t.contents,
                            "before_text": t.before,
                            "after_text": t.after,
                            "selected_text": t.selected,
                        }.items()
                        if v is not None
                    }
                )
            )
        if options.screen_text:
            ctx.content_text = options.screen_text
        return ctx

    # Running streams -----------------------------------------------------------------------------

    def _channel(self) -> TranscriptionChannel:
        return TranscriptionChannel(self._target)

    def _collect(
        self,
        responses: Iterator[pb.Response],
        sent: float,
        start: float,
        end: float,
        began: float,
        on_message: Callable[[pb.Response], None] | None,
    ) -> Piece:
        raw = formatted = text = ""
        status, model, skip = "UNSPECIFIED", "", ""
        received = transcribed = 0.0
        for resp in responses:
            if on_message:
                on_message(resp)
            if resp.HasField("heartbeat"):
                received = max(received, resp.heartbeat.audio_received_seconds)
            if resp.HasField("state"):
                st = resp.state
                transcribed = max(transcribed, st.progress.transcriber.ToNanoseconds() / 1e9)
                raw = st.raw_text.content or raw
                formatted = st.formatted_text.content or formatted
            if resp.HasField("result"):
                r = resp.result
                status = pb.ResultStatus.Name(r.status).removeprefix("RESULT_STATUS_")
                model, skip = r.transcript_origin, r.format_skip_reason
                text = r.output.plaintext or text
        text = (text or formatted or raw).strip()
        if status == "ERROR" and not text:
            raise ProtocolError("The server returned an error status and no transcript.")
        return Piece(
            start,
            end,
            text,
            raw.strip(),
            formatted.strip(),
            status,
            model,
            skip,
            sent,
            received,
            transcribed,
            time.monotonic() - began,
        )

    def transcribe_pcm(
        self,
        pcm: bytes,
        options: DictationOptions | None = None,
        *,
        start: float = 0.0,
        speed: float = 0.0,
        on_message: Callable[[pb.Response], None] | None = None,
    ) -> Piece:
        """Transcribe raw 16 kHz mono PCM16 in one stream. `speed` > 0 paces the upload (1 = real time)."""
        options = options or DictationOptions()
        init = self.build_init(options)
        context = self.build_context(options)
        pkts = audio.packets(pcm)

        def requests() -> Iterator[pb.Request]:
            yield (
                pb.Request(init=init, context=context, commit=pb.COMMIT_FALSE)
                if context
                else pb.Request(init=init, commit=pb.COMMIT_FALSE)
            )
            began = time.monotonic()
            for i in range(0, max(len(pkts), 1), BATCH_PACKETS):
                last = i + BATCH_PACKETS >= len(pkts)
                yield pb.Request(
                    payload=pb.Payload(audio_packets=pb.AudioPackets(items=pkts[i : i + BATCH_PACKETS])),
                    commit=pb.COMMIT_TRUE if last else pb.COMMIT_FALSE,
                )
                if speed > 0 and not last:
                    due = began + (i + BATCH_PACKETS) * audio.PACKET_MS / 1000 / speed
                    time.sleep(max(0.0, due - time.monotonic()))

        sent = audio.seconds(pcm)
        began = time.monotonic()
        timeout = sent / max(speed, 1.0) + 300
        with self._channel() as chan:
            responses = chan.stream(
                requests(), self.credentials.token().value, formatting=options.formatting, timeout=timeout
            )
            return self._collect(responses, sent, start, start + sent, began, on_message)

    def transcribe_file(
        self,
        path: str | Path,
        options: DictationOptions | None = None,
        *,
        max_piece: float = DEFAULT_PIECE_SECONDS,
        retries: int = 2,
        on_progress: Callable[[int, int, Piece], None] | None = None,
    ) -> Transcript:
        """Transcribe an audio or video file, cutting it at pauses into pieces of at most `max_piece` s."""
        options = options or DictationOptions()
        # Long files are decoded one piece at a time, so memory stays at a few megabytes whatever the length.
        # Without ffprobe the duration is unknown and the whole file is decoded at once.
        total = audio.probe_duration(path)
        whole = audio.decode_pcm(path) if total is None or total <= max_piece else None
        if whole is not None:
            total = audio.seconds(whole)
        pauses = audio.find_pauses(path) if total > max_piece else []
        plan = audio.plan_pieces(total, pauses, max_piece)
        pieces: list[Piece] = []
        for n, (start, end) in enumerate(plan, 1):
            if whole is not None:
                chunk = audio.slice_pcm(whole, start, end)
            else:
                chunk = audio.decode_pcm(path, start=start, duration=end - start, allow_empty=True)
                if not chunk:
                    continue
            for attempt in range(retries + 1):
                try:
                    piece = self.transcribe_pcm(chunk, options, start=start)
                    break
                except FlowError as exc:
                    transient = exc.status in {c.name for c in TRANSIENT}
                    if attempt == retries or not transient:
                        raise
                    time.sleep(5 * (attempt + 1))
            pieces.append(piece)
            if on_progress:
                on_progress(n, len(plan), piece)
        text = "\n\n".join(p.text for p in pieces if p.text)
        raw = "\n\n".join(p.raw for p in pieces if p.raw)
        return Transcript(text, raw, total, pieces, str(path))

    def transcribe_http(self, path: str | Path, options: DictationOptions | None = None) -> dict:
        """Transcribe a short file in one HTTP call (`POST /llm/dictation`), the app's fallback route.

        The body is `{"request": {access_token, audio, pipeline, language, app, context, user, metadata}}`,
        with the audio as a base64 WAV. The answer has `status`, `asr_text` (raw), `llm_text` (formatted) and
        `detected_language`. Live 28 Nov: a 3 s clip came back formatted. Length limits are untested, so use
        `transcribe_file` for recordings.

        The access token travels in the body, as the app sends it. It is never part of an error: a refused
        request is retried once with a fresh token in the body, and any token text is removed from the error
        message and detail.
        """
        import base64
        import subprocess

        options = options or DictationOptions()
        proc = subprocess.run(
            [
                audio._ffmpeg(),
                "-v",
                "error",
                "-nostdin",
                "-i",
                str(path),
                "-vn",
                "-ac",
                "1",
                "-ar",
                str(audio.SAMPLE_RATE),
                "-f",
                "wav",
                "-",
            ],
            capture_output=True,
        )
        wav = proc.stdout
        if proc.returncode != 0 or not wav:
            raise FlowError(f"ffmpeg could not decode {path}: {proc.stderr.decode(errors='replace')[-300:]}")
        settings = self.settings
        pipeline = ["transcribe", "align"] + (["format"] if options.formatting else [])
        request = {
            "access_token": "",
            "audio": base64.b64encode(wav).decode(),
            "audio_packets": None,
            "pipeline": pipeline,
            "language": options.languages if options.languages is not None else settings.languages,
            "app": options.app_type or "other",
            "context": {
                "app": {
                    "name": options.app_name or "",
                    "bundle_id": "",
                    "type": options.app_type or "other",
                    "url": options.url or "",
                },
                "dictionary_context": settings.dictionary + settings.starred,
                "user_first_name": settings.first_name,
                "user_last_name": settings.last_name,
            },
            "user": {"uuid": settings.user_id},
            "metadata": {"session_id": self._session_id, "environment": "production"},
        }

        def send() -> dict:
            token = self.credentials.token().value
            try:
                answer = self.rest.post(
                    "/llm/dictation", {"request": {**request, "access_token": token}}, timeout=300
                )
            except FlowError as exc:
                raise _without_token(exc, token) from None
            return answer if isinstance(answer, dict) else {}

        try:
            return send()
        except AuthError:  # the REST client refreshed its own session; the body must carry the new token too
            return send()

    def live(
        self, options: DictationOptions | None = None, on_message: Callable[[pb.Response], None] | None = None
    ) -> LiveSession:
        """A stream fed while audio is produced: `send(pcm)` repeatedly, then `finish()` for the text."""
        return LiveSession(self, options or DictationOptions(), on_message)


_ABORT = object()  # queued by LiveSession.abort(): end the request stream without a commit


_JWT = re.compile(r"eyJ[A-Za-z0-9_-]{8,}(?:\.[A-Za-z0-9_-]*){0,2}")


def _without_token(exc: FlowError, token: str) -> FlowError:
    """The same error with the token, or any piece of a JSON Web Token, replaced by `<token>`."""

    def scrub(value):
        if isinstance(value, str):
            return _JWT.sub("<token>", value.replace(token, "<token>") if token else value)
        if isinstance(value, dict):
            return {k: scrub(v) for k, v in value.items()}
        if isinstance(value, list):
            return [scrub(v) for v in value]
        return value

    return type(exc)(scrub(str(exc)), status=exc.status, detail=scrub(exc.detail))


class LiveSession:
    """A dictation stream that accepts audio as it arrives (16 kHz mono PCM16 bytes)."""

    MAX_SECONDS = 240.0

    def __init__(
        self,
        dictation: Dictation,
        options: DictationOptions,
        on_message: Callable[[pb.Response], None] | None,
    ) -> None:
        self._dictation = dictation
        self._options = options
        self._on_message = on_message
        self._queue: queue.Queue[bytes | object | None] = queue.Queue(maxsize=600)
        self._buffer = bytearray()
        self._sent = 0
        self._finished = False
        self._aborted = False
        self._chan: TranscriptionChannel | None = None
        self._result: Piece | None = None
        self._error: BaseException | None = None
        self._thread: threading.Thread | None = None

    def __enter__(self) -> LiveSession:
        self.start()
        return self

    def __exit__(self, exc_type, *rest) -> None:
        if exc_type is None:
            self.finish()
        else:
            self.abort()

    def abort(self) -> None:
        """Stop without a result: no commit is sent and the call is cancelled, so the thread ends at once."""
        if self._finished:
            return
        self._finished = self._aborted = True
        self._queue.put(_ABORT)
        if self._chan is not None:
            self._chan.close()
        if self._thread:
            self._thread.join(5)

    def start(self) -> None:
        init = self._dictation.build_init(self._options)

        def requests() -> Iterator[pb.Request]:
            yield pb.Request(init=init, commit=pb.COMMIT_FALSE)
            while True:
                item = self._queue.get()
                if item is _ABORT:
                    return
                if item is None:
                    yield pb.Request(commit=pb.COMMIT_TRUE)
                    return
                yield pb.Request(
                    payload=pb.Payload(audio_packets=pb.AudioPackets(items=audio.packets(item))),
                    commit=pb.COMMIT_FALSE,
                )

        def run() -> None:
            began = time.monotonic()
            try:
                with self._dictation._channel() as chan:
                    self._chan = chan
                    responses = chan.stream(
                        requests(),
                        self._dictation.credentials.token().value,
                        formatting=self._options.formatting,
                        timeout=self.MAX_SECONDS + 120,
                    )
                    self._result = self._dictation._collect(responses, 0.0, 0.0, 0.0, began, self._on_message)
            except BaseException as exc:  # surfaced in finish(); a cancelled call after abort() is expected
                if not self._aborted:
                    self._error = exc

        self._thread = threading.Thread(target=run, daemon=True)
        self._thread.start()

    @property
    def result(self) -> Piece | None:
        """The finished result, once `finish()` (or leaving the `with` block) has run."""
        return self._result if self._thread is not None and not self._thread.is_alive() else None

    @property
    def full(self) -> bool:
        """True once the session holds `MAX_SECONDS` of audio; later audio is not sent."""
        return self._sent >= int(self.MAX_SECONDS * audio.BYTES_PER_SECOND)

    def send(self, pcm: bytes) -> None:
        """Queue audio; it is sent in one-second requests.

        Audio beyond `MAX_SECONDS` is dropped and `full` becomes true, so `finish()` still delivers the text
        of everything up to the limit.
        """
        if self._finished:
            raise FlowError("this live session has finished; start another")
        self._buffer.extend(pcm)
        step = BATCH_PACKETS * audio.PACKET_BYTES
        while len(self._buffer) >= step:
            self._push(bytes(self._buffer[:step]))
            del self._buffer[:step]

    def _push(self, chunk: bytes) -> None:
        room = int(self.MAX_SECONDS * audio.BYTES_PER_SECOND) - self._sent
        chunk = chunk[: max(0, room) // 2 * 2]
        if chunk:
            self._sent += len(chunk)
            self._queue.put(chunk)

    def finish(self, timeout: float = 120.0) -> Piece:
        if self._finished:
            if self._result is None:
                raise ProtocolError("the live session ended without a result")
            return self._result
        self._finished = True
        if self._buffer:
            self._push(bytes(self._buffer))
            self._buffer.clear()
        self._queue.put(None)
        if self._thread:
            self._thread.join(timeout)
        if self._error:
            raise self._error
        if self._result is None:
            raise ProtocolError("the live session ended without a result")
        sent = self._sent / audio.BYTES_PER_SECOND
        self._result.sent_seconds, self._result.end = sent, sent
        return self._result
