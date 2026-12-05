# Murmur

Discord bots for [Meadow](https://github.com/meadow-lang/meadow): the
gateway, kept connected; the HTTP API, kept within its rate limits; and slash
commands declared as values, registered and dispatched from the same
declaration. It speaks version 10 of Discord's API, over
[WebSocket](https://github.com/meadow-lang/WebSocket).

```meadow
use Murmur

def ping : Command = slash "ping" "Answers pong" (\ctx i args -> let r = respond ctx i (text "pong") in ())

def echo : Command =
  slash "echo" "Says it back" (\ctx i args -> say ctx i (argText "text" args))
  |> withOption (stringOption "text" "What to say" |> required)

fun say (ctx : Context) (i : Interaction) (what : Maybe String) : () ! Eff =
  let d = defer ctx i False in
  let f = followUp ctx i (text "you said: ${match what with | Just w -> w | None -> "nothing"}") in
  ()

fun onMessage (ctx : Context) (m : Message) : () ! Eff =
  if m.content == "!ping" then (let r = reply ctx m (text "pong") in ()) else ()

fun main () =
  match getEnv "DISCORD_TOKEN" with
  | None -> println "set DISCORD_TOKEN"
  | Just t ->
      match
        bot t
        |> withIntents [Intent.Guilds, Intent.GuildMessages, Intent.MessageContent]
        |> withCommands [ping, echo]
        |> withHandlers { handlers | message = onMessage }
        |> registerGlobally
        |> run
      with
      | Ok _ -> println "stopped"
      | Err e -> println (errorMessage e)
```

[`examples/PingPong`](examples/PingPong) is that bot, ready to run with a
token.

## A bot

`bot token` is a bot that asks for nothing and does nothing; the `with…`
functions add to it, and `run` connects it.

| | |
|---|---|
| `withIntents [Intent.Guilds, …]` | which events Discord sends. `GuildMembers`, `GuildPresences` and `MessageContent` are privileged: switch them on in the Developer Portal too |
| `on handler` | one function, `Context -> Event -> () ! Eff`, for every event -- interactions a command ran among them |
| `withHandlers { handlers \| message = …, ready = … }` | a record of handlers, one per kind: `ready`, `message`, `interaction` (only those no command ran), `other` |
| `withCommands [ping, echo]` | slash commands, dispatched to by name |
| `registerGlobally`, `registerIn guild` | register the commands when READY: globally, or in one guild, where they show at once |
| `withShard id count` | one shard of several |
| `withConcurrency n` | at most `n` events' handlers at once (16 unless set) |
| `withApi`, `withGateway`, `withTiming` | another API base or gateway (a proxy, a test), and the loop's timing |

An `Event` is `Ready`, `Resumed`, `MessageCreate`, `MessageUpdate`,
`MessageDelete`, `GuildCreate`, `GuildUpdate`, `GuildDelete`,
`InteractionCreate`, or `Other name json` for every dispatch not named --
including any Discord adds later. Each model keeps the JSON it was read from
as `raw`, for the fields it does not name.

Each event's handlers run on a thread of their own, at most
`withConcurrency` at once, with at most a thousand events waiting (more are
dropped, and the log says so), so a slow one holds up nothing -- not the
heartbeat, not the next event -- and two may run at once. A handler is given
a `Context`: `stop ctx` ends the bot (`run` answers `Ok ()`), and
`setPresence ctx "idle" "chess"` and `sendGateway ctx op data` talk to the
gateway, kept under 100 sends a minute of the 120 Discord allows.

## Commands

A command is a value: `slash name description run`, with options.

```meadow
def roll : Command =
  slash "roll" "Rolls dice" rollDice
  |> withOption (integerOption "sides" "How many sides" |> required |> choice "six" (jInt 6) |> choice "twenty" (jInt 20))
  |> withOption (userOption "for" "Who for")
```

`commandJson` is what Discord registers, and the same value dispatches: when
an interaction for `roll` arrives, `rollDice ctx interaction args` runs, its
arguments read by the kinds the options declare -- `argInt "sides" args`,
`argId "for" args`, `argText`, `argNumber`, `argFlag` -- each `None` where it
was not given or is not of that kind.

An interaction has to be answered within three seconds: `respond` with a
message, or `defer` and then, within fifteen minutes, `editReply` or
`followUp`. `text "…" |> ephemeral` is seen only by the user who asked.

## The API

The endpoints take the `Context` first and answer a model or an `Error`:
`createMessage`, `reply`, `editMessage`, `deleteMessage`, `getChannel`,
`getGuild`, `putGlobalCommands`, `putGuildCommands`, `respond`, `defer`,
`deferUpdate`, `editReply`, `deleteReply`, `followUp`, `gatewayInfo`. A
message is `Content`: `text`, `embeds`, `withEmbed`, `replyingTo`,
`ephemeral`; an embed is `embed |> withTitle … |> withField …`. Mentions in
what a bot sends ping no one unless it says `pinging`: a bot that echoes its
users should not be made to ping @everyone. Anything not covered goes through
`call ctx.rest method path body`, which answers the JSON.

Every request carries a User-Agent of the form Discord asks for, and
`Authorization: Bot …` -- except an interaction's callback and a webhook's
with its token, which that token authorises. Each keeps to the rate limits:
each route's bucket as the `X-RateLimit-*` headers describe it, split by
channel, guild, webhook or interaction; the global limit of fifty a second,
which interaction callbacks are left out of, so that an interaction can
always be answered in time; and a 429, waited out for its `retry_after` and
sent again, up to three times. No wait is longer than a minute, whatever a
response says, and a request whose waits would take longer than its
`patience` (a minute) answers `RateLimited` at once. The limits are shared by
every handler.

An id that is not a snowflake, a token with anything but letters, digits,
`.`, `_` and `-` in it, a `#` in a path, a header with a line break, or one
this package sets itself (`Host`, `Authorization`, `Content-Length`,
`Transfer-Encoding`, `Connection`) is `Refused`, and
nothing is sent: none of them can make a request into another. An
`X-Audit-Log-Reason` is percent-encoded, as Discord asks.

An `Error` is `Http status code message` (Discord's own code: 10003 is
Unknown Channel, 50013 Missing Permissions), `Unauthorized`, `RateLimited ms`,
`Transport`, `Malformed`, `Refused`, or `Gateway code why`.

## The gateway

`run` asks `GET /gateway/bot` where to connect -- a gateway it is told of
has to be `wss://`, on port 443, of a host under discord.gg, as does a
session's resume URL; one named
with `withGateway` may be anything -- and then:

- after HELLO, heartbeats on a thread of its own, the first after a random
  part of the interval; a beat whose predecessor was never acknowledged
  means the connection is a zombie, and it is replaced. A HELLO without an
  interval above 0 is not one, and the connection is replaced too;
- sends IDENTIFY, with the intents and the shard, or RESUME, with the
  session and the last sequence number, on the session's
  `resume_gateway_url`;
- on RECONNECT, or a close that allows it, connects again and resumes; on
  INVALID_SESSION, resumes or waits one to five seconds and identifies
  afresh; on 4007 and 4009, identifies afresh; on 4008, waits ten seconds;
- on 4004 (a bad token), 4010 to 4014 (shards, the API version, intents),
  stops, with `Gateway code why`.

It does not hammer a gateway that turns it away. Every reconnect has a
random part, and sessions that end before READY or RESUMED -- or less than a
minute after -- one after another, are followed by longer and longer waits,
from a second to a minute. A connection that has had no HELLO in 25 seconds
is given up on, and counts the same. Two IDENTIFYs go at least five seconds
apart, timed from when each was sent. And since Discord resets the token of
a bot that starts its thousand sessions a day, when the API says five or
fewer are left a run asks again, and waits for them to be counted afresh
(`reset_after`) rather than identify.

`Murmur.Gateway` is the protocol as a pure state machine, `step session
input`, which the tests drive directly.

## The token

A token is a `Token`, which shows as `Token(…)` when displayed or debugged,
and is kept XORed with a constant so that not even `show` prints its text.
It leaves only in the `Authorization` header and the IDENTIFY and RESUME it
has to be in. Text that may hold it -- an error's message, a response's
body, a WebSocket error -- passes through `redact`, which blanks the token
and the tokens in interaction and webhook paths, before it goes into an
error or the log; and it is redacted whole before it is cut short, so not
even part of a token is left. The tests check the display, `show`, the
errors, and every line a run logs.

## Keeping up with Discord

Discord publishes its HTTP API as an OpenAPI document,
[discord-api-spec](https://github.com/discord/discord-api-spec).
[`spec/PINNED`](spec/PINNED) holds the commit of it Murmur was last checked
against, and [`spec/USED`](spec/USED) the operations and schemas Murmur
calls and reads. Each week -- or on demand -- the `spec-watch` workflow
compares the pin with the spec's latest commit; when they differ,
[`tools/spec_diff.py`](tools/spec_diff.py) writes what changed, first in what
Murmur uses (fields added, removed or retyped, values of enums), then
everything else, and that is the body of one open issue, updated as the spec
moves. Moving the pin closes it. The spec covers HTTP only: the gateway's
events are not in it.

## What it does not do yet

- **Voice**, **zlib** or **ETF** on the gateway (it asks for plain JSON),
  and the gateway's `zstd`; **sharding** beyond one shard per `run` (several
  runs on threads, each `withShard i n`, work, with no IDENTIFY queue between
  them: each keeps its own five seconds).
- Counting the requests Cloudflare counts as invalid (10,000 in ten minutes
  bans an IP).
- Buttons, menus and modals: their interactions arrive (`kind` is
  `Component` or `Modal`) and `deferUpdate` answers them, but there are no
  builders for components.
- Attachments: no multipart uploads.
- Most endpoints: members, roles, reactions, threads, webhooks, audit log.
  `call` reaches them, as JSON.
- Generating the models from the spec. The models are written by hand;
  generating them -- by a tool in Meadow, under `tools/` -- is future work.

## AI disclosure

Murmur is written with AI coding agents: Anthropic's Claude, through Claude
Code. Most of the code, the tests, the documentation and the commit messages
in this repository were written by an agent, under the direction of the
project's author, who decides the design and what goes in. Read it, and rely
on it, with that in mind.

## Install

```sh
meadow add meadow-lang/Murmur
```

## Licence

BSD 3-Clause: see [LICENSE](LICENSE).
