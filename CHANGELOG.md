# Software Factory Changelog

## [1.71.0](https://github.com/baphled/software-factory/compare/v1.70.0...v1.71.0) (2027-01-02)

### Features

* **dispatcher:** hold a lock for each start (PLAN-SF-149 DSI3) ([#403](https://github.com/baphled/software-factory/issues/403)) ([a0e78b9](https://github.com/baphled/software-factory/commit/a0e78b957c8a92a415adaf92baebb1bea29d5f0b))

### Bug Fixes

* **gates:** let a declared guard pass on the base (PLAN-SF-157 GRD1) ([#405](https://github.com/baphled/software-factory/issues/405)) ([f3c13df](https://github.com/baphled/software-factory/commit/f3c13df75f9b3be14b7e3944d0525b17d421a81d))
* **gates:** let ship pass a plan's declared guards (PLAN-SF-157 GRD3) ([#407](https://github.com/baphled/software-factory/issues/407)) ([b55ad81](https://github.com/baphled/software-factory/commit/b55ad81396dba9f8b49df296f40322e65dcb3d5f))
* **gates:** list the guards a packet's plan declares (PLAN-SF-157 GRD2) ([#406](https://github.com/baphled/software-factory/issues/406)) ([5f298d3](https://github.com/baphled/software-factory/commit/5f298d3226981788cab1fe8f1303a6c6e2324058))

## [1.70.0](https://github.com/baphled/software-factory/compare/v1.69.0...v1.70.0) (2027-01-01)

### Features

* **signer:** sign an amend of the named head (PLAN-SF-152 AAH1) ([#404](https://github.com/baphled/software-factory/issues/404)) ([7db41e8](https://github.com/baphled/software-factory/commit/7db41e8ecf9b2562a3433424b3e3dfe9b0d72f11))

## [1.69.0](https://github.com/baphled/software-factory/compare/v1.68.0...v1.69.0) (2027-01-01)

### Features

* **dispatcher:** add the start command parts (PLAN-SF-149 DSI1) ([#400](https://github.com/baphled/software-factory/issues/400)) ([65cf7dc](https://github.com/baphled/software-factory/commit/65cf7dc2c912dc8465363e5ae3bc8438fd1a9b43))
* **dispatcher:** add the start verb (PLAN-SF-149 DSI2) ([#401](https://github.com/baphled/software-factory/issues/401)) ([f300611](https://github.com/baphled/software-factory/commit/f30061104b26b796be16d4a4250c703f924c0a6d))
* **gates:** report two precheck gates in CI (PLAN-SF-155 CIG1) ([#402](https://github.com/baphled/software-factory/issues/402)) ([1b5f924](https://github.com/baphled/software-factory/commit/1b5f9241054be8a04116014847c4a9cddeefb8ad))

## [1.68.0](https://github.com/baphled/software-factory/compare/v1.67.0...v1.68.0) (2026-12-31)

### Features

* **pipeline:** refuse a body with a bad case count (PLAN-SF-154 BCN1) ([#399](https://github.com/baphled/software-factory/issues/399)) ([f90b723](https://github.com/baphled/software-factory/commit/f90b7233ca3c092124e882afba892432529b906b))

## [1.67.0](https://github.com/baphled/software-factory/compare/v1.66.0...v1.67.0) (2026-12-31)

### Features

* **dispatcher:** list jobs that a landed job closes (PLAN-SF-148 RDL6) ([#397](https://github.com/baphled/software-factory/issues/397)) ([d968b40](https://github.com/baphled/software-factory/commit/d968b4064a97a58f288e4a27b0f8133aeb576334))
* **pipeline:** count new spec cases unrun (PLAN-SF-154 CNT1) ([#396](https://github.com/baphled/software-factory/issues/396)) ([559460e](https://github.com/baphled/software-factory/commit/559460eeb03fb3197925868e30082f9a5cd87a7a))

## [1.66.0](https://github.com/baphled/software-factory/compare/v1.65.0...v1.66.0) (2026-12-31)

### Features

* **dispatcher:** leave held jobs out of ready (PLAN-SF-148 RDL5) ([#394](https://github.com/baphled/software-factory/issues/394)) ([73df000](https://github.com/baphled/software-factory/commit/73df00052801b70a0c094d7ea34f8b55f63c8e65))
* **dispatcher:** leave started packets out of ready (PLAN-SF-148 RDL2) ([#391](https://github.com/baphled/software-factory/issues/391)) ([744e75c](https://github.com/baphled/software-factory/commit/744e75cc6c642e6dcb9e1c121d37fd000d135613))
* **dispatcher:** list jobs whose blocker has landed (PLAN-SF-148 RDL4) ([#393](https://github.com/baphled/software-factory/issues/393)) ([9c49d68](https://github.com/baphled/software-factory/commit/9c49d68dcc50a99b66387a5c21f2945fc4b64ac5))
* **dispatcher:** list packets that can start now (PLAN-SF-148 RDL1) ([#390](https://github.com/baphled/software-factory/issues/390)) ([5ba3300](https://github.com/baphled/software-factory/commit/5ba3300b1951e1a8dbfd6b36b2b89020cc2ea0a2))
* **dispatcher:** read blocker lines and landings (PLAN-SF-148 RDL3) ([#392](https://github.com/baphled/software-factory/issues/392)) ([7063847](https://github.com/baphled/software-factory/commit/7063847c539b8be355f674cfb606efc3c10334c1))
* **release:** refuse a cut that splits a set (PLAN-SF-153 HCS1) ([#395](https://github.com/baphled/software-factory/issues/395)) ([fad8f71](https://github.com/baphled/software-factory/commit/fad8f715068a89e5c6a6e2909d47f597846f91c1))

## [1.65.0](https://github.com/baphled/software-factory/compare/v1.64.0...v1.65.0) (2026-12-31)

### Features

* **plan-state:** count a plan's packets, read done (PLAN-SF-138 TR4) ([#384](https://github.com/baphled/software-factory/issues/384)) ([426f83e](https://github.com/baphled/software-factory/commit/426f83e80a59a5d843ebfafe32f1e9f0d629730d))
* **precheck:** refuse a change outside its packet (PLAN-SF-079 PSC1) ([#388](https://github.com/baphled/software-factory/issues/388)) ([81d33ff](https://github.com/baphled/software-factory/commit/81d33ffaf92e0956a1f3e3efc3425a78b26b91dd))
* **ship:** carry work onto a moved next (PLAN-SF-151 CARRY1) ([#389](https://github.com/baphled/software-factory/issues/389)) ([c8447cd](https://github.com/baphled/software-factory/commit/c8447cd84c45a859ed1bdff94bfc15984656bde1))

### Bug Fixes

* **next:** a claim reads landed only with a record (PLAN-SF-138 TR6) ([#387](https://github.com/baphled/software-factory/issues/387)) ([d7e716a](https://github.com/baphled/software-factory/commit/d7e716a79762102d0ef62e0276246fb667ffab78))
* **next:** a started or refused packet is never ready (PLAN-SF-138 TR5) ([#386](https://github.com/baphled/software-factory/issues/386)) ([4533f44](https://github.com/baphled/software-factory/commit/4533f444bc1b426b7ffe9b4c92a711730944cb69))

## [1.64.0](https://github.com/baphled/software-factory/compare/v1.63.0...v1.64.0) (2026-12-30)

### Features

* **wait-merge:** merge a behind head with no rebase (PLAN-SF-129 MWR4) ([#380](https://github.com/baphled/software-factory/issues/380)) ([89488c9](https://github.com/baphled/software-factory/commit/89488c964b04ec4f7b3329b3058660483aaf1e26))

## [1.63.0](https://github.com/baphled/software-factory/compare/v1.62.1...v1.63.0) (2026-12-30)

### Features

* **next:** an archived packet holds its dependants (PLAN-SF-138 TR3) ([#382](https://github.com/baphled/software-factory/issues/382)) ([ba20a88](https://github.com/baphled/software-factory/commit/ba20a8861d55b08fd2b4fd9505b864611350763c))

### Bug Fixes

* **pipeline:** sync ignores a stray delivery script (PLAN-SF-143 RSB1) ([#383](https://github.com/baphled/software-factory/issues/383)) ([cd05eba](https://github.com/baphled/software-factory/commit/cd05eba69047bb6fe7fbd7a5b117505822314bec))

## [1.62.1](https://github.com/baphled/software-factory/compare/v1.62.0...v1.62.1) (2026-12-30)

### Bug Fixes

* **install:** keep every plan when installs overlap (PLAN-SF-136 IDX2) ([#381](https://github.com/baphled/software-factory/issues/381)) ([3de51d0](https://github.com/baphled/software-factory/commit/3de51d05bfde589c9328fc5ad401544ea0059dca))

## [1.62.0](https://github.com/baphled/software-factory/compare/v1.61.0...v1.62.0) (2026-12-30)

### Features

* **triage:** bet items a settled decision names (PLAN-SF-139 DMB2) ([#376](https://github.com/baphled/software-factory/issues/376)) ([862f0d1](https://github.com/baphled/software-factory/commit/862f0d1e9d9439e7518f5a5202721ef89bdf5056))

### Bug Fixes

* **install:** build the index from install records (PLAN-SF-136 IDX1) ([#374](https://github.com/baphled/software-factory/issues/374)) ([eaad500](https://github.com/baphled/software-factory/commit/eaad500bbc1a503e6a9e161071958a12bb752575))
* **install:** keep a put-back plan as written (PLAN-SF-136 IDX3) ([#378](https://github.com/baphled/software-factory/issues/378)) ([15d07d9](https://github.com/baphled/software-factory/commit/15d07d945afa57d37f18d9d59f6f33cf36fc2942))

## [1.61.0](https://github.com/baphled/software-factory/compare/v1.60.0...v1.61.0) (2026-12-30)

### Features

* **dispatcher:** run needs the turn's verdict line (PLAN-SF-137 SRC2) ([#375](https://github.com/baphled/software-factory/issues/375)) ([26a1dc8](https://github.com/baphled/software-factory/commit/26a1dc8955c92ba389926f5b82177feead9f4486))

### Bug Fixes

* **next:** drop superseded plan files from next (PLAN-SF-138 TR1) ([#373](https://github.com/baphled/software-factory/issues/373)) ([afa55c1](https://github.com/baphled/software-factory/commit/afa55c1b286000a855ec5cde315a19c173787101))

## [1.60.0](https://github.com/baphled/software-factory/compare/v1.59.0...v1.60.0) (2026-12-30)

### Features

* **pipeline:** read decision pages into entries (PLAN-SF-139 DMB1) ([#371](https://github.com/baphled/software-factory/issues/371)) ([229d776](https://github.com/baphled/software-factory/commit/229d7766313e9ef724bad7fa40ee2180b6f1308a))

### Bug Fixes

* **profile:** refetch a ref that lost the lock race (PLAN-SF-141 FTR1) ([#372](https://github.com/baphled/software-factory/issues/372)) ([d3e4476](https://github.com/baphled/software-factory/commit/d3e4476489e066126cc99ca3626acccd82505cc6))

## [1.59.0](https://github.com/baphled/software-factory/compare/v1.58.3...v1.59.0) (2026-12-30)

### Features

* **pipeline:** install and attest weigh the review (PLAN-SF-091 WS2) ([#366](https://github.com/baphled/software-factory/issues/366)) ([59bbefb](https://github.com/baphled/software-factory/commit/59bbefb68fbb7c5de83717e8bc75734343f966e0))

## [1.58.3](https://github.com/baphled/software-factory/compare/v1.58.2...v1.58.3) (2026-12-30)

### Bug Fixes

* **delivery-status:** read a store delivery's folder (PLAN-SF-123 DSS1) ([#370](https://github.com/baphled/software-factory/issues/370)) ([d0c92f5](https://github.com/baphled/software-factory/commit/d0c92f50122d6cb0a5321b36ce1ff9c90607efb8))

## [1.58.2](https://github.com/baphled/software-factory/compare/v1.58.1...v1.58.2) (2026-12-30)

### Bug Fixes

* **pipeline:** ignore replace refs in the proofs (PLAN-SF-096 RR1) ([#369](https://github.com/baphled/software-factory/issues/369)) ([e091f62](https://github.com/baphled/software-factory/commit/e091f628a49775429790a7ed4281859b7e2492c7))

## [1.58.1](https://github.com/baphled/software-factory/compare/v1.58.0...v1.58.1) (2026-12-30)

### Bug Fixes

* **wait-merge:** use the delivery's own reviewer (PLAN-SF-140 RKY1) ([#367](https://github.com/baphled/software-factory/issues/367)) ([9e72c91](https://github.com/baphled/software-factory/commit/9e72c9135f07fd3644c95dfb2725bc4c5d89cf1a))

## [1.58.0](https://github.com/baphled/software-factory/compare/v1.57.0...v1.58.0) (2026-12-30)

### Features

* **dispatcher:** watch restarts a stopped turn (PLAN-SF-133 WRS1) ([#368](https://github.com/baphled/software-factory/issues/368)) ([7ce3e8c](https://github.com/baphled/software-factory/commit/7ce3e8c5b2057ef293f1b9a603e10fe56329034b))

### Bug Fixes

* **reconcile:** publish a refusal's fixed reason (PLAN-SF-130 RES1) ([#365](https://github.com/baphled/software-factory/issues/365)) ([d3fcc1a](https://github.com/baphled/software-factory/commit/d3fcc1aadb00c699d51671402c5312832bc572a1))

## [1.57.0](https://github.com/baphled/software-factory/compare/v1.56.0...v1.57.0) (2026-12-30)

### Features

* **build-record:** keep a merged delivery's record (PLAN-SF-134 KEEP2) ([#364](https://github.com/baphled/software-factory/issues/364)) ([dcf2a8f](https://github.com/baphled/software-factory/commit/dcf2a8f7891a5001057ddcb37e6d7a7529dcd258))

## [1.56.0](https://github.com/baphled/software-factory/compare/v1.55.0...v1.56.0) (2026-12-30)

### Features

* **admission:** admit without strict checks (PLAN-SF-129 MWR3) ([#360](https://github.com/baphled/software-factory/issues/360)) ([e76b545](https://github.com/baphled/software-factory/commit/e76b54571a294fe812ff4a6d45f170da75369bd8))
* **dispatcher:** watch writes a beat file (PLAN-SF-119 WCH4) ([#362](https://github.com/baphled/software-factory/issues/362)) ([71f8a39](https://github.com/baphled/software-factory/commit/71f8a39dd365473f385f935a57eb43da8a8783aa))
* **pipeline:** judge a behind head, try it on next (PLAN-SF-129 MWR1) ([#363](https://github.com/baphled/software-factory/issues/363)) ([4478113](https://github.com/baphled/software-factory/commit/4478113ca149ea0e29432f4fa4bf217261db2ef7))

## [1.55.0](https://github.com/baphled/software-factory/compare/v1.54.0...v1.55.0) (2026-12-30)

### Features

* **dispatcher:** watch prints each step end (PLAN-SF-119 WCH3) ([#358](https://github.com/baphled/software-factory/issues/358)) ([1dd47bd](https://github.com/baphled/software-factory/commit/1dd47bdc9105d906da8abdb558149ac2f7283671))
* **ship:** refuse a merged delivery before fetch (PLAN-SF-134 KEEP1) ([#359](https://github.com/baphled/software-factory/issues/359)) ([4698feb](https://github.com/baphled/software-factory/commit/4698feb85c5546efda864546c27a130a44fe1ec1))

### Bug Fixes

* **plans:** print each plan file's state in its row (PLAN-SF-078 ST2) ([#361](https://github.com/baphled/software-factory/issues/361)) ([81630ad](https://github.com/baphled/software-factory/commit/81630ad7c176e74db0b60342c700ba73f0ed5944))

## [1.54.0](https://github.com/baphled/software-factory/compare/v1.53.0...v1.54.0) (2026-12-30)

### Features

* **fix-plan:** let a fix change factory.toml (PLAN-SF-131 TOML1) ([#357](https://github.com/baphled/software-factory/issues/357)) ([96bb4b1](https://github.com/baphled/software-factory/commit/96bb4b1ab7b4193f3a375034d2b73bb042d0c1c8))

## [1.53.0](https://github.com/baphled/software-factory/compare/v1.52.1...v1.53.0) (2026-12-30)

### Features

* **adr:** number an accepted draft ADR (PLAN-SF-118 ADA2) ([#353](https://github.com/baphled/software-factory/issues/353)) ([2a7ee38](https://github.com/baphled/software-factory/commit/2a7ee38a47f173fbe7e4f0b76cae58c0e95542ea))
* **dispatcher:** stop the watch cleanly (PLAN-SF-119 WCH2) ([#354](https://github.com/baphled/software-factory/issues/354)) ([3c53b96](https://github.com/baphled/software-factory/commit/3c53b96945d4190c9cbeccd99fcdf943d1f53ad2))

## [1.52.1](https://github.com/baphled/software-factory/compare/v1.52.0...v1.52.1) (2026-12-30)

### Bug Fixes

* **factory:** review bar says deliveries run at once (PLAN-SF-128 BAR1) ([#355](https://github.com/baphled/software-factory/issues/355)) ([6a6baca](https://github.com/baphled/software-factory/commit/6a6bacae916dcec453f6aee4cf12c267bb3c54ae))

## [1.52.0](https://github.com/baphled/software-factory/compare/v1.51.0...v1.52.0) (2026-12-29)

### Features

* **adr:** accept an ADR from a design review (PLAN-SF-118 ADA1b) ([#351](https://github.com/baphled/software-factory/issues/351)) ([3183633](https://github.com/baphled/software-factory/commit/3183633e385bf1c369c4d23dbf7ecfdd4d2f4174))
* **plan-lint:** count store ADRs as accepted (PLAN-SF-118 ADA3) ([#352](https://github.com/baphled/software-factory/issues/352)) ([ec59eb6](https://github.com/baphled/software-factory/commit/ec59eb63229456b67f4d57c31ea8eb2e7ba9dc5f))

### Bug Fixes

* **pipeline:** read a bare plan name in plan review (PLAN-SF-122 BARE1) ([#350](https://github.com/baphled/software-factory/issues/350)) ([33c7948](https://github.com/baphled/software-factory/commit/33c7948152895121bbf99d509b6b0968eed266f3))

## [1.51.0](https://github.com/baphled/software-factory/compare/v1.50.1...v1.51.0) (2026-12-29)

### Features

* **checks:** read a saved design-review verdict (PLAN-SF-118 ADA1a) ([#346](https://github.com/baphled/software-factory/issues/346)) ([f57c5e6](https://github.com/baphled/software-factory/commit/f57c5e61723efc99bb6a7d041469bf1d05b9c838))
* **pipeline:** add a dispatcher watch for stalls (PLAN-SF-119 WCH1) ([#348](https://github.com/baphled/software-factory/issues/348)) ([6b8e1fc](https://github.com/baphled/software-factory/commit/6b8e1fccfdb287628bfaff0953801202ffcbce7d))

### Bug Fixes

* **pipeline:** drop a PR merged at another head (PLAN-SF-120 QMG1) ([#347](https://github.com/baphled/software-factory/issues/347)) ([8c54c20](https://github.com/baphled/software-factory/commit/8c54c2022cc89cc8e2dfec94b31445c69989365c))
* **pipeline:** merge a queued head between polls (PLAN-SF-121 AFW1) ([#349](https://github.com/baphled/software-factory/issues/349)) ([e50d0f0](https://github.com/baphled/software-factory/commit/e50d0f0ca1fcf1f1f018a266587c72d3f69791fe))

## [1.50.1](https://github.com/baphled/software-factory/compare/v1.50.0...v1.50.1) (2026-12-29)

### Bug Fixes

* **pipeline:** give plan state its two helpers (PLAN-SF-102 PSH1) ([#345](https://github.com/baphled/software-factory/issues/345)) ([729bf1d](https://github.com/baphled/software-factory/commit/729bf1d0de2958ceb38c97c2e107de4ef71a1ad8))

## [1.50.0](https://github.com/baphled/software-factory/compare/v1.49.1...v1.50.0) (2026-12-28)

### Features

* **triage:** add the triage verb and resume line (PLAN-SF-115 TRI4) ([#343](https://github.com/baphled/software-factory/issues/343)) ([b2f35f7](https://github.com/baphled/software-factory/commit/b2f35f79da9e115b0550ad11848285501c971abe))
* **triage:** bet the items a decision covers (PLAN-SF-115 TRI3) ([#342](https://github.com/baphled/software-factory/issues/342)) ([f91479a](https://github.com/baphled/software-factory/commit/f91479a7efc66b783a285db8c55388839ba00dbc))
* **triage:** report what the settled rules bet (PLAN-SF-115 TRI2) ([#340](https://github.com/baphled/software-factory/issues/340)) ([1254d85](https://github.com/baphled/software-factory/commit/1254d856ce52a70addc98f551428474cec04713c))

### Bug Fixes

* **intake:** keep the item body when it is bet (PLAN-SF-115 TRI1) ([#338](https://github.com/baphled/software-factory/issues/338)) ([399ee22](https://github.com/baphled/software-factory/commit/399ee22ec3cbd03806ebe36aee30818f495fac92))
* **stages:** add the front-of-line stage page (PLAN-SF-099 FRONT1) ([#339](https://github.com/baphled/software-factory/issues/339)) ([25df677](https://github.com/baphled/software-factory/commit/25df677278dd57bbf4346a83a1560cbb8b05f029))

## [1.49.1](https://github.com/baphled/software-factory/compare/v1.49.0...v1.49.1) (2026-12-27)

### Bug Fixes

* **admission:** import AdmissionError in publish.py (PLAN-SF-112 ADM1) ([#336](https://github.com/baphled/software-factory/issues/336)) ([ff282a7](https://github.com/baphled/software-factory/commit/ff282a7cd6b4df6392d57d510cad3f693d278025))

## [1.49.0](https://github.com/baphled/software-factory/compare/v1.48.0...v1.49.0) (2026-12-27)

### Features

* **pipeline:** restart a stopped turn once with run (PLAN-SF-106 RUN3) ([#335](https://github.com/baphled/software-factory/issues/335)) ([ffd3b04](https://github.com/baphled/software-factory/commit/ffd3b049df377097fd74f5834cc87641226154a2))

## [1.48.0](https://github.com/baphled/software-factory/compare/v1.47.0...v1.48.0) (2026-12-27)

### Features

* **pipeline:** bound a command to its session (PLAN-SF-106 RUN2) ([#333](https://github.com/baphled/software-factory/issues/333)) ([ce868ed](https://github.com/baphled/software-factory/commit/ce868edcc020d58084440cba4cede31ea5f3c60a))

### Bug Fixes

* **pipeline:** refuse a stale base in a body check (PLAN-SF-111 BASE1) ([#334](https://github.com/baphled/software-factory/issues/334)) ([0035f57](https://github.com/baphled/software-factory/commit/0035f57e1f462c78b4d7b7b37cd9532a6472b4bb))

## [1.47.0](https://github.com/baphled/software-factory/compare/v1.46.0...v1.47.0) (2026-12-27)

### Features

* **pipeline:** age a stalled row by its record (PLAN-SF-106 RUN1) ([#331](https://github.com/baphled/software-factory/issues/331)) ([231b8f3](https://github.com/baphled/software-factory/commit/231b8f301bccb09e26db8b64cfc348b55a26037e))

### Bug Fixes

* **packet:** move an archived packet on slug reuse (PLAN-SF-098 RPS1) ([#332](https://github.com/baphled/software-factory/issues/332)) ([4741119](https://github.com/baphled/software-factory/commit/47411191ded2807cf07d9a3e1f6cf10f1bc61998))

## [1.46.0](https://github.com/baphled/software-factory/compare/v1.45.0...v1.46.0) (2026-12-26)

### Features

* **pipeline:** the list reads records in store mode (PLAN-SF-105 RST3) ([#330](https://github.com/baphled/software-factory/issues/330)) ([0300367](https://github.com/baphled/software-factory/commit/030036746b2c1999f1c9838bbc1bf7abe7f145bc))
* **pipeline:** the list shows why a turn stopped (PLAN-SF-105 RST2) ([#328](https://github.com/baphled/software-factory/issues/328)) ([9a96502](https://github.com/baphled/software-factory/commit/9a96502ffe91e73c82e8ad4a5b279209224e4790))

### Bug Fixes

* **pipeline:** open pull requests block no release (PLAN-SF-108 RGP1) ([#327](https://github.com/baphled/software-factory/issues/327)) ([1a9f5b5](https://github.com/baphled/software-factory/commit/1a9f5b5f546709f4dd453872c9ede82e6e363fb8))
* **release-sync:** add the integration option (PLAN-SF-107 RSN1) ([#329](https://github.com/baphled/software-factory/issues/329)) ([6bc124f](https://github.com/baphled/software-factory/commit/6bc124f6ee8acd845991745efbbe7cb2e48b2e17))

## [1.45.0](https://github.com/baphled/software-factory/compare/v1.44.0...v1.45.0) (2026-12-26)

### Features

* **pipeline:** a stopped turn leaves a rerun record (PLAN-SF-105 RST1) ([#326](https://github.com/baphled/software-factory/issues/326)) ([6734aa1](https://github.com/baphled/software-factory/commit/6734aa11eefd5ef1f87d9d1ca70a9f579781b703))
* **pipeline:** add the plan state rule module (PLAN-SF-078 ST1) ([#314](https://github.com/baphled/software-factory/issues/314)) ([d76b99c](https://github.com/baphled/software-factory/commit/d76b99cb9629b715c25f4436aebc45ad6c85cf53))
* **pipeline:** add the widget rules check (PLAN-SF-086 WG1) ([#322](https://github.com/baphled/software-factory/issues/322)) ([04364ac](https://github.com/baphled/software-factory/commit/04364ac743242872338ac5dca8404dc3d863a587))
* **pipeline:** keep a started plan frozen in flight (PLAN-SF-084 FP1) ([#317](https://github.com/baphled/software-factory/issues/317)) ([ba14fae](https://github.com/baphled/software-factory/commit/ba14fae6fadd49dae202f56dc25471ecab8e1453))
* **pipeline:** list the work that has stalled (PLAN-SF-097 PICK1) ([#324](https://github.com/baphled/software-factory/issues/324)) ([9256ddd](https://github.com/baphled/software-factory/commit/9256ddd1596c18153127a3c3bdb4f53953c14aae))
* **pipeline:** refuse a review that weighs no path (PLAN-SF-091 WS1) ([#313](https://github.com/baphled/software-factory/issues/313)) ([ff5eb23](https://github.com/baphled/software-factory/commit/ff5eb23f306d6f33317be29ddff4adfcbf9a86d9))
* **pipeline:** refuse a spec case green on the base (PLAN-SF-080 RBS1) ([#318](https://github.com/baphled/software-factory/issues/318)) ([3ab0645](https://github.com/baphled/software-factory/commit/3ab0645300d7229c7c9a3edd3af12c6285a1ff80))
* **pipeline:** refuse an unasked owner decision (PLAN-SF-095 EN1) ([#319](https://github.com/baphled/software-factory/issues/319)) ([01f2bee](https://github.com/baphled/software-factory/commit/01f2bee8ebb79a9741cee759e9da1f0f1690e363))
* **pipeline:** the ask gate writes a register entry (PLAN-SF-095 DG1) ([#312](https://github.com/baphled/software-factory/issues/312)) ([e8a1b38](https://github.com/baphled/software-factory/commit/e8a1b383d10726bc80627a31c58a0889bca5527e))

### Bug Fixes

* **pipeline:** a stage step loads less of the profile (PLAN-SF-100 SB1) ([#316](https://github.com/baphled/software-factory/issues/316)) ([d67cb48](https://github.com/baphled/software-factory/commit/d67cb481b78d437672e2fa1b969ab54e49211b7e))
* **pipeline:** list owed findings, mark installs (PLAN-SF-081 OW1) ([#320](https://github.com/baphled/software-factory/issues/320)) ([cf7db64](https://github.com/baphled/software-factory/commit/cf7db647adaa5237f750bf718264c639c99e7c1f))
* **pipeline:** the stage writer is found beside stage_note.sh and a lost timing line fails the stage (PLAN-SF-092 WB1) ([#311](https://github.com/baphled/software-factory/issues/311)) ([2f4e8c8](https://github.com/baphled/software-factory/commit/2f4e8c827f742199b87eaa8822e5e89f88eb6502))
* **pipeline:** try a network fault again, then stop (PLAN-SF-064 NR1) ([#315](https://github.com/baphled/software-factory/issues/315)) ([55b9f9a](https://github.com/baphled/software-factory/commit/55b9f9aa5d169e61a9c2be95da2d5ff534c41e59))
* **signers:** add a git proof of a clean rebase (PLAN-SF-104 RBG1) ([#323](https://github.com/baphled/software-factory/issues/323)) ([f5509e8](https://github.com/baphled/software-factory/commit/f5509e8a26715f9e537b3b9e501839a8de1feae6))
* **signers:** sign a clean queue rebase with no turn (PLAN-SF-101 RBG2) ([#325](https://github.com/baphled/software-factory/issues/325)) ([b527895](https://github.com/baphled/software-factory/commit/b527895cd2c79af2d28b86a33b028bc7aefd11b9))
* **stages:** two stage pages state the timing line (PLAN-SF-092 WB2) ([#321](https://github.com/baphled/software-factory/issues/321)) ([501bf69](https://github.com/baphled/software-factory/commit/501bf6922f25e18865e0fb726c748035b548d221))

## [1.44.0](https://github.com/baphled/software-factory/compare/v1.43.0...v1.44.0) (2026-12-25)

### Features

* **pipeline:** add the owner inbox reader (PLAN-SF-076 OI1) ([#308](https://github.com/baphled/software-factory/issues/308)) ([e424131](https://github.com/baphled/software-factory/commit/e424131ed8e9335ac33f732ccf339cc762bd2e7e))

### Bug Fixes

* **pipeline:** blank profile audit skips bytecode caches (PLAN-SF-090 BP1) ([#309](https://github.com/baphled/software-factory/issues/309)) ([7756750](https://github.com/baphled/software-factory/commit/775675007309ac82c99be730c697807245eca4d4))
* **pipeline:** the store check's open review findings (PLAN-SF-077 SR1) ([#310](https://github.com/baphled/software-factory/issues/310)) ([0f9cc2b](https://github.com/baphled/software-factory/commit/0f9cc2bee1e3a290b8da40f1a90ce0aecf602536))

## [1.43.0](https://github.com/baphled/software-factory/compare/v1.42.0...v1.43.0) (2026-12-25)

### Features

* **pipeline:** ask gate searches the store first (PLAN-SF-072 AG1) ([#304](https://github.com/baphled/software-factory/issues/304)) ([225756d](https://github.com/baphled/software-factory/commit/225756dc62fcc962f89bee7f0c75a4c950447cb4))
* **pipeline:** stage runs append the job timing line (PLAN-SF-074 SW1) ([#307](https://github.com/baphled/software-factory/issues/307)) ([8ab4195](https://github.com/baphled/software-factory/commit/8ab419506bf689833a7da790f669db3e528a9242))
* **pipeline:** the store check flags structure drift (PLAN-SF-073 IC1) ([#305](https://github.com/baphled/software-factory/issues/305)) ([e53a77b](https://github.com/baphled/software-factory/commit/e53a77b7a94d1280fed4994223e18d8e54a787cd))

### Bug Fixes

* **pipeline:** release sync accepts the live worktree (PLAN-SF-075 BW1) ([#306](https://github.com/baphled/software-factory/issues/306)) ([abd4ef7](https://github.com/baphled/software-factory/commit/abd4ef7859b0a0c7a41fd326ca7a22a5137f7316))

## [1.42.0](https://github.com/baphled/software-factory/compare/v1.41.0...v1.42.0) (2026-12-25)

### Features

* **pipeline:** fill a one-packet fix plan from a bug's fields (PLAN-SF-052 BL1) ([#293](https://github.com/baphled/software-factory/issues/293)) ([a62e38e](https://github.com/baphled/software-factory/commit/a62e38e53c0bb820dcbb2d8c07310c22b8b0b144))
* **pipeline:** no plan review starts on a plan the lint refuses (PLAN-SF-053 LR1) ([#292](https://github.com/baphled/software-factory/issues/292)) ([bc45f40](https://github.com/baphled/software-factory/commit/bc45f407ab7fc323b624d325e82f5b33d0c39604))
* **pipeline:** record, look up and bet intake items (PLAN-SF-067 TI1) ([#302](https://github.com/baphled/software-factory/issues/302)) ([89b454e](https://github.com/baphled/software-factory/commit/89b454ef052688a7cdef373bc3d7590dbca19f06))
* **pipeline:** refuse a plan past the revision cap (PLAN-SF-062 BX1) ([#301](https://github.com/baphled/software-factory/issues/301)) ([d7c640f](https://github.com/baphled/software-factory/commit/d7c640fe4bcf32bdf2d5a0d77d117313bdd45356))
* **pipeline:** review a large plan one packet per turn (PLAN-SF-054 PT1) ([#295](https://github.com/baphled/software-factory/issues/295)) ([e71a7a3](https://github.com/baphled/software-factory/commit/e71a7a3d05f3914dfbf3de988bfc438f62fb7b0f))
* **pipeline:** the next-packet answer holds back a new plan at the WIP limit (PLAN-SF-059 WP1) ([#303](https://github.com/baphled/software-factory/issues/303)) ([1f0e200](https://github.com/baphled/software-factory/commit/1f0e2006311f18d71d287458357e289504efc247))
* **pipeline:** the next-packet answer reads the plan rows (PLAN-SF-025 DV4) ([#298](https://github.com/baphled/software-factory/issues/298)) ([5af3f96](https://github.com/baphled/software-factory/commit/5af3f966aa8820090a3801759b5ca3d1160c5803))
* **pipeline:** the plan lint holds a plan to the profile's method and caps (PLAN-SF-055 PM1) ([#294](https://github.com/baphled/software-factory/issues/294)) ([e7601ba](https://github.com/baphled/software-factory/commit/e7601ba3c9612c5e5d39dabb56e14a3d99fbcb32))
* **pipeline:** the plan template's pitch, checked on named fields (PLAN-SF-058 TP1) ([#300](https://github.com/baphled/software-factory/issues/300)) ([170c660](https://github.com/baphled/software-factory/commit/170c6604981190f25d59af229a9891734e1504ce))
* **research:** add the last three research gates (PLAN-SF-020 RG1) ([#287](https://github.com/baphled/software-factory/issues/287)) ([0389d8a](https://github.com/baphled/software-factory/commit/0389d8a3b38a85b0e84a47e5f349664a421650e8))

### Bug Fixes

* **pipeline:** a packet is made and approved only from the newest installed revision (PLAN-SF-045 SG1) ([#288](https://github.com/baphled/software-factory/issues/288)) ([fd91c8c](https://github.com/baphled/software-factory/commit/fd91c8c3aa19d427364197e3542a7f73c7f6d874))
* **pipeline:** lint each plan a pi-review turn writes (PLAN-SF-061 PH1) ([#296](https://github.com/baphled/software-factory/issues/296)) ([8dad177](https://github.com/baphled/software-factory/commit/8dad1772af083f59316e5d86f27529b73fcdb61e))
* **pipeline:** the control character spec reaches exit 2 through a packet record (PLAN-SF-070 MRD1) ([#297](https://github.com/baphled/software-factory/issues/297)) ([425fc5d](https://github.com/baphled/software-factory/commit/425fc5d26582d3c253e04fedc33760c5b16258c7))
* **pipeline:** the pi call in pi-review.sh reads /dev/null (PLAN-SF-050 SI1) ([#291](https://github.com/baphled/software-factory/issues/291)) ([7005baa](https://github.com/baphled/software-factory/commit/7005baa27569ca7013180401bc9c1300dfb1ccc9))
* **pipeline:** the plan lint refuses a plan that names an ADR the project does not hold (PLAN-SF-045 SG2) ([#289](https://github.com/baphled/software-factory/issues/289)) ([f8aa086](https://github.com/baphled/software-factory/commit/f8aa0860e583dda15f646c0cb57ff493a2b5239b))
* **pipeline:** write the merge record through the writer's link (PLAN-SF-063 MRL1) ([#299](https://github.com/baphled/software-factory/issues/299)) ([86e0fa8](https://github.com/baphled/software-factory/commit/86e0fa8a37adee672d2d53291ae9690f49835c57))

## [1.41.0](https://github.com/baphled/software-factory/compare/v1.40.0...v1.41.0) (2026-12-23)

### Features

* **factory:** the factory turns the ADR gate on, before each push and in CI (PLAN-SF-002 KA5) ([#279](https://github.com/baphled/software-factory/issues/279)) ([abd598d](https://github.com/baphled/software-factory/commit/abd598d8dc9ef1d7f14b1f338872c3923a438c49))
* **pipeline:** a new project is born with its ADR folder and its tree (PLAN-SF-002 KA4b) ([#273](https://github.com/baphled/software-factory/issues/273)) ([234a1c8](https://github.com/baphled/software-factory/commit/234a1c833c654329b51c3230a77f41ef92e97ab6))
* **pipeline:** a patch whose independent check did not pass is refused at open and attest (PLAN-SF-022 CRG1) ([#277](https://github.com/baphled/software-factory/issues/277)) ([76639a2](https://github.com/baphled/software-factory/commit/76639a2481499177876d5ec43b6b5808c7405171))
* **pipeline:** name merged packets with no record (PLAN-SF-032 MPR12) ([#281](https://github.com/baphled/software-factory/issues/281)) ([5d6a944](https://github.com/baphled/software-factory/commit/5d6a9444f3225019a2adb220e8b94f0e0a0899a0))
* **pipeline:** the job templates carry front matter and the PR body check refuses it (PLAN-SF-033 FMD3) ([#271](https://github.com/baphled/software-factory/issues/271)) ([19b94f5](https://github.com/baphled/software-factory/commit/19b94f5297f18917988677acf57b22b99f93375c))
* **pipeline:** the landing scripts name the packet in the title and call the writer (PLAN-SF-032 MPR15) ([#282](https://github.com/baphled/software-factory/issues/282)) ([a5b22cd](https://github.com/baphled/software-factory/commit/a5b22cdbcb56a1927703a1bcb29eb144e7228431))
* **pipeline:** the merge wait records each merge (PLAN-SF-032 MPR9) ([#280](https://github.com/baphled/software-factory/issues/280)) ([b8ed6ef](https://github.com/baphled/software-factory/commit/b8ed6ef4ab043e66308f903ff663efaf693395ab))
* **pipeline:** the pages and the factory command name the repository's landing scripts (PLAN-SF-032 MPR4) ([#275](https://github.com/baphled/software-factory/issues/275)) ([b841d46](https://github.com/baphled/software-factory/commit/b841d46b02f598d3a4a5b686b6d7c80b4588fb86))
* **pipeline:** write merge records after a dry run (PLAN-SF-032 MPR14) ([#284](https://github.com/baphled/software-factory/issues/284)) ([b9deb27](https://github.com/baphled/software-factory/commit/b9deb278aff44ef507e2ff3e616e71ae615de36f))
* **workflow:** put the three landing scripts in the repository (PLAN-SF-032 MPR3) ([#269](https://github.com/baphled/software-factory/issues/269)) ([a29cf59](https://github.com/baphled/software-factory/commit/a29cf599dda71d7e1c2a5fba1a3230bf03d5675c))

### Bug Fixes

* **adr:** the decision log block holds no blank lines (PLAN-SF-002 KA5b) ([#285](https://github.com/baphled/software-factory/issues/285)) ([530304b](https://github.com/baphled/software-factory/commit/530304b52fdce316be69a48f9662f2c049d51862))
* **pipeline:** every retry of a refused merge event leaves one line in the delivery folder (PLAN-SF-022 WMV1) ([#274](https://github.com/baphled/software-factory/issues/274)) ([74d238e](https://github.com/baphled/software-factory/commit/74d238efdbb385fed22aeae17a6579c6940c7a5b))
* **pipeline:** pin the wait-merge retry in specs (PLAN-SF-022 WMS1) ([#268](https://github.com/baphled/software-factory/issues/268)) ([9440152](https://github.com/baphled/software-factory/commit/9440152e8f17d73f196e1c907e130bf3ec78c523))

## [1.40.0](https://github.com/baphled/software-factory/compare/v1.39.0...v1.40.0) (2026-12-22)

### Features

* **pipeline:** require a scope in every pull request title and commit (PLAN-SF-037 PTS1) ([#265](https://github.com/baphled/software-factory/issues/265)) ([2108ee6](https://github.com/baphled/software-factory/commit/2108ee6a4f135397df6173cd795f660e805763a1))
* **pipeline:** the merge writer writes the delivery note and finds the job from the packet (PLAN-SF-032 MPR7) ([#264](https://github.com/baphled/software-factory/issues/264)) ([5115781](https://github.com/baphled/software-factory/commit/511578163c06848a3ee8030a5504b5fc45df7428))

### Bug Fixes

* **install:** accept the live worktree of a bare repository (PLAN-SF-037 ILW1) ([#266](https://github.com/baphled/software-factory/issues/266)) ([42912c2](https://github.com/baphled/software-factory/commit/42912c23d45dd2ff36bac4babc12d7384cf3ad34))

## [1.39.0](https://github.com/baphled/software-factory/compare/v1.38.0...v1.39.0) (2026-12-22)

### Features

* **pipeline:** list merged packets from titles (PLAN-SF-032 MPR11) ([#259](https://github.com/baphled/software-factory/issues/259)) ([77c0a3a](https://github.com/baphled/software-factory/commit/77c0a3a499b5ddcf3635363b9a739299568fbb7b))
* **pipeline:** one command adds front matter to existing job documents (PLAN-SF-033 FMD15) ([#258](https://github.com/baphled/software-factory/issues/258)) ([3027bce](https://github.com/baphled/software-factory/commit/3027bce2720ca5402fad3398e023df9576ba811e))
* **pipeline:** one command writes a job's landed file, once (PLAN-SF-032 MPR6) ([#255](https://github.com/baphled/software-factory/issues/255)) ([04012ee](https://github.com/baphled/software-factory/commit/04012eefea20a8535a4123e7c8170960049688a8))
* **pipeline:** one reading of a document's front matter (PLAN-SF-033 FMD1) ([#256](https://github.com/baphled/software-factory/issues/256)) ([2c9ad87](https://github.com/baphled/software-factory/commit/2c9ad873c97beb1d51ef5d40821c1006d902e502))
* **pipeline:** the next-packet answer and job pages read the body first line ([#261](https://github.com/baphled/software-factory/issues/261)) ([9c6e7b5](https://github.com/baphled/software-factory/commit/9c6e7b5cd20db132c777518aedbd7025705a08d0))
* **workflow:** move the job status, claim and start scripts into the repository ([#253](https://github.com/baphled/software-factory/issues/253)) ([20c8086](https://github.com/baphled/software-factory/commit/20c80867143e4ee01df2069616beb2b6db678aa1))
* **workflow:** show a landing the pipeline started as not finished ([#254](https://github.com/baphled/software-factory/issues/254)) ([d3a91e7](https://github.com/baphled/software-factory/commit/d3a91e75970a7b52d9d4ca9e195e0391b48c377c))

### Bug Fixes

* **next:** read only the newest plan revision and list every ready packet ([#252](https://github.com/baphled/software-factory/issues/252)) ([bbc3058](https://github.com/baphled/software-factory/commit/bbc305838950bfca3a0e868a4746f70cbcdd1ca6))
* **pipeline:** the newest revision of a plan alone owns its packet ids (PLAN-SF-036 PLF1) ([#262](https://github.com/baphled/software-factory/issues/262)) ([3d1a45d](https://github.com/baphled/software-factory/commit/3d1a45dc331dc7fca56ef85232c7b4dac0cc5da2))
* **pipeline:** the status script reads the first line of a document's body (PLAN-SF-033 FMD17) ([#263](https://github.com/baphled/software-factory/issues/263)) ([f421613](https://github.com/baphled/software-factory/commit/f4216134bdd1be1afe1c5b55cbee3b4a4a5ee42f))
* **pipeline:** write the delivery note by rename so a crash cannot cut it ([#260](https://github.com/baphled/software-factory/issues/260)) ([b1ebcbf](https://github.com/baphled/software-factory/commit/b1ebcbf23c3f55187e203ea09ed11b181cd9c1ca))

## [1.38.0](https://github.com/baphled/software-factory/compare/v1.37.0...v1.38.0) (2026-12-21)

### Features

* a check of the evidence store's pages against the documentation rules ([#243](https://github.com/baphled/software-factory/issues/243)) ([3fa057a](https://github.com/baphled/software-factory/commit/3fa057a415cc4b5f8fa4aa57d0499d664cd56dab))
* a delivery's files can start in the evidence store ([#245](https://github.com/baphled/software-factory/issues/245)) ([c9446aa](https://github.com/baphled/software-factory/commit/c9446aae5e6a587dc74282410e92adb527a61712))
* a plan template that is valid by construction ([#240](https://github.com/baphled/software-factory/issues/240)) ([9193b02](https://github.com/baphled/software-factory/commit/9193b02b7bd23031b18577ffc854e98b16e27542))
* merge queue prune command, with stage 05 corrected ([#234](https://github.com/baphled/software-factory/issues/234)) ([3a340d1](https://github.com/baphled/software-factory/commit/3a340d19f06ee132f69e15de5c11e44e6dff2cdc))
* one command lints a plan before its review ([#239](https://github.com/baphled/software-factory/issues/239)) ([137b7fb](https://github.com/baphled/software-factory/commit/137b7fb90b42ddf1cfc8d5db13c662a90389e3d8))
* one page of documentation rules in every project's evidence tree ([#242](https://github.com/baphled/software-factory/issues/242)) ([56418f4](https://github.com/baphled/software-factory/commit/56418f4beb7cb6fc9156953a3b4fb98f7d4f4bb8))
* **pipeline:** list the findings signed reviews left open ([#248](https://github.com/baphled/software-factory/issues/248)) ([176104c](https://github.com/baphled/software-factory/commit/176104c51ea12a543c0b6851d14cb1f0e2fd77a6))
* **pipeline:** one command copies a slug's scratch files into the evidence store ([#250](https://github.com/baphled/software-factory/issues/250)) ([af127fe](https://github.com/baphled/software-factory/commit/af127fe5d4b96a7e4768c70019b35ed2565d2be3))
* **pipeline:** ship and open-pr keep a delivery's files in the evidence store ([#246](https://github.com/baphled/software-factory/issues/246)) ([5591c7e](https://github.com/baphled/software-factory/commit/5591c7ea3efeae3b7c383fa93d108741a42213eb))
* **pipeline:** the evidence tree command writes an entry page for the job folders ([#247](https://github.com/baphled/software-factory/issues/247)) ([8d5e8a2](https://github.com/baphled/software-factory/commit/8d5e8a259114c56ebc49d2a437715d1ee9c086f7))
* **pipeline:** the review and signing scripts keep their files in the evidence store ([#249](https://github.com/baphled/software-factory/issues/249)) ([c85379a](https://github.com/baphled/software-factory/commit/c85379aec71a05f4b4752b034ec74c1dda766c3b))
* **pipeline:** turn the plain-name rule on for every project ([#214](https://github.com/baphled/software-factory/issues/214)) ([e5d24c1](https://github.com/baphled/software-factory/commit/e5d24c1a266db157519b67f70ed33ad86ea2b9ce))
* release resume command that refuses without a trace ([#235](https://github.com/baphled/software-factory/issues/235)) ([2b3c29f](https://github.com/baphled/software-factory/commit/2b3c29f355d6da36ae1cabb3dd86213bde7f2078))
* templates for reviews and notes, and one page of the records code writes ([#241](https://github.com/baphled/software-factory/issues/241)) ([ef1c545](https://github.com/baphled/software-factory/commit/ef1c5457ba8bde2146e1f21bf6ad8395e4b9ba64))
* the plan index finds its vault and is never written empty ([#238](https://github.com/baphled/software-factory/issues/238)) ([208920c](https://github.com/baphled/software-factory/commit/208920cc7b5d04addb69290bba80d0e9b0440669))
* the store's page check runs from the tree check and the precheck ([#244](https://github.com/baphled/software-factory/issues/244)) ([57ddd87](https://github.com/baphled/software-factory/commit/57ddd87ca642eae9267f54c9532221159970d0fe))

### Bug Fixes

* make release installs the release into the live checkout ([#236](https://github.com/baphled/software-factory/issues/236)) ([cb6e0ec](https://github.com/baphled/software-factory/commit/cb6e0ec37d3096e7b68275e75b8af1b0fa7b4cdc))
* **pipeline:** count a packet a landed job delivered in the next answer ([#233](https://github.com/baphled/software-factory/issues/233)) ([b4ac236](https://github.com/baphled/software-factory/commit/b4ac2364f26997c3b237e0b4b2fbfcab6e3e2991))
* **pipeline:** wait-merge sends a refused queue event again ([#232](https://github.com/baphled/software-factory/issues/232)) ([a367d5a](https://github.com/baphled/software-factory/commit/a367d5a89285f3c06356052e71a800e254d6264e))
* refuse plan front matter that is not valid one-line YAML ([#237](https://github.com/baphled/software-factory/issues/237)) ([261fc2e](https://github.com/baphled/software-factory/commit/261fc2e5321fd0fdcc5c35b388aeb595415477d5))
* **release:** hand the release tool its own worktree's home ([#251](https://github.com/baphled/software-factory/issues/251)) ([f98117f](https://github.com/baphled/software-factory/commit/f98117f1a884c214ae1d2049faf9e2964fff29ec))

## [1.37.0](https://github.com/baphled/software-factory/compare/v1.36.0...v1.37.0) (2026-12-20)

### Features

* **approval:** sign and record a plan's packets in one batch ([#224](https://github.com/baphled/software-factory/issues/224)) ([1c3cac8](https://github.com/baphled/software-factory/commit/1c3cac8dd546538057a25c325230301fce2ed67e))
* **checks:** a plan must cite the review rows, owner words or jobs it came from ([#217](https://github.com/baphled/software-factory/issues/217)) ([5c1b608](https://github.com/baphled/software-factory/commit/5c1b6085df358fc8380445c13ec76a66036833bb))
* **ci:** run the pipeline suite in parallel ([#227](https://github.com/baphled/software-factory/issues/227)) ([36b57cc](https://github.com/baphled/software-factory/commit/36b57cc6cd91b6c4740c284189e4812f452ca667))
* **pipeline:** build the pull request title from the packet's plain title ([#210](https://github.com/baphled/software-factory/issues/210)) ([63a841a](https://github.com/baphled/software-factory/commit/63a841a04f331b0bc75647eb60f57569799dc9ad))
* **plans:** a verb prints the rows of the plan index ([#212](https://github.com/baphled/software-factory/issues/212)) ([459c19e](https://github.com/baphled/software-factory/commit/459c19e1e0032a62f324e6a5b171279830ae6d07))
* **plans:** list every act only the owner can do in one run ([#222](https://github.com/baphled/software-factory/issues/222)) ([7b23d9f](https://github.com/baphled/software-factory/commit/7b23d9f759aed270eff8b986293f0a51fd760047))
* **queue:** attest joins the merge queue and only the head merges ([#215](https://github.com/baphled/software-factory/issues/215)) ([4bde764](https://github.com/baphled/software-factory/commit/4bde76449d9493ec3678d75ace66143df784112a))
* **queue:** check entries behind the head early where paths are disjoint ([#218](https://github.com/baphled/software-factory/issues/218)) ([96505c8](https://github.com/baphled/software-factory/commit/96505c8b3662d07112c981c7084324573322dab1))
* **release:** release notes name each packet by its plain title ([#221](https://github.com/baphled/software-factory/issues/221)) ([cbaa997](https://github.com/baphled/software-factory/commit/cbaa9972d9f6389a1882d7fc4010961338c4f863))
* **release:** the release gate installs each release into the publisher ([#219](https://github.com/baphled/software-factory/issues/219)) ([64ddb83](https://github.com/baphled/software-factory/commit/64ddb8380a47dcfae02e229c0c8ce0a3362745fc))

### Bug Fixes

* **adr:** the ADR folder lands with the paths it needs ([#216](https://github.com/baphled/software-factory/issues/216)) ([40c3921](https://github.com/baphled/software-factory/commit/40c39215193fa1bb0512fa0be520ac828453ed3d))
* **ci:** run the release and push workflows' pipeline suite in parallel ([#228](https://github.com/baphled/software-factory/issues/228)) ([3aeea7e](https://github.com/baphled/software-factory/commit/3aeea7ed3fc730982f51dbfc72e41a55bf0f3053))

## [1.36.0](https://github.com/baphled/software-factory/compare/v1.35.0...v1.36.0) (2026-12-19)

### Features

* **ci:** check a pull request's title and body for plain names ([#208](https://github.com/baphled/software-factory/issues/208)) ([56ea5e0](https://github.com/baphled/software-factory/commit/56ea5e0422bfe3cd181dbd9014c1aaa5a9feeacd))
* **dataview:** read a page from a folder that is not a worktree ([#200](https://github.com/baphled/software-factory/issues/200)) ([fa064be](https://github.com/baphled/software-factory/commit/fa064becd2ccaf59024b5e9a9e6c9756ac396312))
* **pipeline:** read which plans have finished and their level ([#201](https://github.com/baphled/software-factory/issues/201)) ([6c90e77](https://github.com/baphled/software-factory/commit/6c90e77f40c027b181a29386ab49cc4c93361f4b))
* **pipeline:** release.auto accepts plan, and a finished plan makes a release due ([#202](https://github.com/baphled/software-factory/issues/202)) ([6dda3b5](https://github.com/baphled/software-factory/commit/6dda3b5113dd8c4ef00aabd9cfbfcf5c2854708b))
* **pipeline:** the plain-name check reads a pull request title, body and commit subject ([#205](https://github.com/baphled/software-factory/issues/205)) ([9cc0d39](https://github.com/baphled/software-factory/commit/9cc0d39b5d34ad35caf77b4b1cd1a7cb6d03480c))
* **pipeline:** under plan, an old commit or a breaking fix releases without a plan ([#203](https://github.com/baphled/software-factory/issues/203)) ([f6cdead](https://github.com/baphled/software-factory/commit/f6cdeade3a8989190af0faf942d22589253a5e8a))
* **plans:** the plan check reads every mention, table and field ([#198](https://github.com/baphled/software-factory/issues/198)) ([04a556c](https://github.com/baphled/software-factory/commit/04a556cc5bf81f457e4cb7c0dcbfd0931a4ce5c0))
* **plans:** the plan index holds a Dataview block of its plan rows ([#206](https://github.com/baphled/software-factory/issues/206)) ([daf7701](https://github.com/baphled/software-factory/commit/daf770199c1038929c1c3c2ee9cc422e479657a1))
* **queue:** add the reference merge queue that reproduces the vectors ([#196](https://github.com/baphled/software-factory/issues/196)) ([65eb55c](https://github.com/baphled/software-factory/commit/65eb55c8739e081c90f083077441081288eedd4c))

### Bug Fixes

* **pipeline:** release-due writes no bytecode and survives an odd plan ([#204](https://github.com/baphled/software-factory/issues/204)) ([70b86bf](https://github.com/baphled/software-factory/commit/70b86bf2cd9a2c78976d402faa1fb3853be592f5))
* **plans:** accept a plain name beside an id in the plan validator ([#194](https://github.com/baphled/software-factory/issues/194)) ([7915b7c](https://github.com/baphled/software-factory/commit/7915b7c448d5723ca6c302c8e172fa5a1b66034c))
* **plans:** keep the index rows of plans an install is not asked for ([#197](https://github.com/baphled/software-factory/issues/197)) ([467ae98](https://github.com/baphled/software-factory/commit/467ae985090d66d65c5bf6d37581b45e6f4f8d56))

## [1.35.0](https://github.com/baphled/software-factory/compare/v1.34.1...v1.35.0) (2026-12-18)

### Features

* **attest:** review and execution records are signed by a signer turn ([#186](https://github.com/baphled/software-factory/issues/186)) ([badd786](https://github.com/baphled/software-factory/commit/badd7864d31375d82f03b0066128cb0ad63c3140))
* **bundle:** add a manifest of bundled files and a check that it covers the route ([#176](https://github.com/baphled/software-factory/issues/176)) ([af635c1](https://github.com/baphled/software-factory/commit/af635c163c06ee614e0e0cdfcdfbb1cd5cee166b))
* **bundle:** bundle neutral review roles and name them in the profile ([#191](https://github.com/baphled/software-factory/issues/191)) ([125141f](https://github.com/baphled/software-factory/commit/125141fd726a242be0ba930d37ff6bfa03f2475c))
* **bundle:** factory software bundle shows each file's state per runtime ([#184](https://github.com/baphled/software-factory/issues/184)) ([893e7ba](https://github.com/baphled/software-factory/commit/893e7ba8e11f9a300a34478ba4791de30bad1f42))
* **bundle:** factory software export copies the bundle into a folder ([#185](https://github.com/baphled/software-factory/issues/185)) ([cbb722b](https://github.com/baphled/software-factory/commit/cbb722be59ffc88005ff2de2ac399a192978f9c7))
* **bundle:** install links every bundled Pi file, checking all first ([#182](https://github.com/baphled/software-factory/issues/182)) ([ab9628f](https://github.com/baphled/software-factory/commit/ab9628fa15d7c2be11da82a9d34ed5dcdbc78ff7))
* **bundle:** the skill and command reach Claude Code and opencode ([#190](https://github.com/baphled/software-factory/issues/190)) ([84d15d9](https://github.com/baphled/software-factory/commit/84d15d9dd197506a2e3efd46125292c960480c6a))
* **extensions:** bundle the keys-folder and live-checkout guards ([#189](https://github.com/baphled/software-factory/issues/189)) ([e558705](https://github.com/baphled/software-factory/commit/e558705ab48c38f2acf4e20b91f762218f709388))
* **pipeline:** add the review.signers profile key ([#169](https://github.com/baphled/software-factory/issues/169)) ([3f4a1f3](https://github.com/baphled/software-factory/commit/3f4a1f3fd95481a931f2ff147ea014f41337646e))
* **pipeline:** factory software next prints the next ready packet and its command ([#177](https://github.com/baphled/software-factory/issues/177)) ([579006a](https://github.com/baphled/software-factory/commit/579006aada973fd5c9c4692fed26a1da02b44a4d))
* **pipeline:** let an owner decision carry a default the agent proceeds on ([#173](https://github.com/baphled/software-factory/issues/173)) ([ea5050b](https://github.com/baphled/software-factory/commit/ea5050b25f817f86a3d3151a5651ba6f4ef1eb28))
* **pipeline:** refuse text that routes a signature or an install to the owner ([#170](https://github.com/baphled/software-factory/issues/170)) ([1ba365c](https://github.com/baphled/software-factory/commit/1ba365c2e74613ae25ef4878906c9a35b3d408b6))
* **plans:** list every plan's title, kind and status, from the folders ([#192](https://github.com/baphled/software-factory/issues/192)) ([375d9b7](https://github.com/baphled/software-factory/commit/375d9b74d639abc743363059d74c81626fa39e2e))
* **plans:** the installer refuses unless a signer installs a reviewed plan ([#187](https://github.com/baphled/software-factory/issues/187)) ([0cac209](https://github.com/baphled/software-factory/commit/0cac2090bb81ee835ab1e10fae0e9b58abb47c60))
* **profile:** add plain-name check settings with spec and vectors ([#175](https://github.com/baphled/software-factory/issues/175)) ([9d3941e](https://github.com/baphled/software-factory/commit/9d3941ecf1f4846e026b6c85e3478e7b7291fb5b))
* **research:** add the research-note gate, reported not required ([#174](https://github.com/baphled/software-factory/issues/174)) ([fbc5b5b](https://github.com/baphled/software-factory/commit/fbc5b5b893f6a0d309bb4fde619ea57fb0ab9961))
* **signers:** plan approval is signed by a third session, a signer ([#183](https://github.com/baphled/software-factory/issues/183)) ([8e4c0d2](https://github.com/baphled/software-factory/commit/8e4c0d2962593e3bf20ed17eedb795014cf2b3df))
* **specs:** the FIFO merge queue as a contract with vectors ([#188](https://github.com/baphled/software-factory/issues/188)) ([a184d2e](https://github.com/baphled/software-factory/commit/a184d2e9044741074acd5ef5938ca741a3cab9f9))
* **status:** print the packet's plain title in new_packet and status ([#178](https://github.com/baphled/software-factory/issues/178)) ([64dd008](https://github.com/baphled/software-factory/commit/64dd008f56d6a98278f75864c5c93aacd8941ac4))

### Bug Fixes

* **bundle:** quote the reviewer role's description and check front matter ([#193](https://github.com/baphled/software-factory/issues/193)) ([2cd0bc7](https://github.com/baphled/software-factory/commit/2cd0bc7e91a7956ad9a4f54e00f20774eb894235))
* **checks:** accept a sentence that says the owner does not sign ([#179](https://github.com/baphled/software-factory/issues/179)) ([5aeb55b](https://github.com/baphled/software-factory/commit/5aeb55b96e485772169e07250513aecf70c8131b))
* **docs:** install only from the live checkout, run documented commands ([#165](https://github.com/baphled/software-factory/issues/165)) ([f0879b1](https://github.com/baphled/software-factory/commit/f0879b1f1cd01deed4720430596f25df3d4863a6))
* **gates:** list both sides of renames and mode changes for when_paths ([#168](https://github.com/baphled/software-factory/issues/168)) ([9786c26](https://github.com/baphled/software-factory/commit/9786c267c0421726b6543ea55690da6b40e7914d))
* **pipeline:** install the publisher only from the live checkout ([#167](https://github.com/baphled/software-factory/issues/167)) ([25f5f19](https://github.com/baphled/software-factory/commit/25f5f19659ddd9b2b9f4e3d338189a5c3c987f10))
* **pipeline:** show superseded and continued deliveries as finished ([#172](https://github.com/baphled/software-factory/issues/172)) ([696d059](https://github.com/baphled/software-factory/commit/696d0596b47de0f258290f579c168c5d4de3f640))
* **pipeline:** wait-merge re-runs a required job left pending, once ([#180](https://github.com/baphled/software-factory/issues/180)) ([3300e88](https://github.com/baphled/software-factory/commit/3300e88b75b58a71376a026b557aac0cae5402c3)), references [#163](https://github.com/baphled/software-factory/issues/163)

## [1.34.1](https://github.com/baphled/software-factory/compare/v1.34.0...v1.34.1) (2026-12-17)

### Bug Fixes

* **admission:** admit a pure mode change in the changed-file binding ([#166](https://github.com/baphled/software-factory/issues/166)) ([4476a40](https://github.com/baphled/software-factory/commit/4476a4051bf5260be81c5b050673e63aaa97d4d4))

## [1.34.0](https://github.com/baphled/software-factory/compare/v1.33.0...v1.34.0) (2026-12-17)

### Features

* **release:** add factory software release-due, a read-only check of whether a release is due ([#158](https://github.com/baphled/software-factory/issues/158)) ([8b1488c](https://github.com/baphled/software-factory/commit/8b1488cf82c6363df12fe5d4dbe676afe606695a))
* **release:** hold one run lock across make release and the gate ([#159](https://github.com/baphled/software-factory/issues/159)) ([3de1091](https://github.com/baphled/software-factory/commit/3de10918d3f5054302ea507377fd277c3fb54c3c))
* **release:** let the profile turn on unattended releases, off by default ([#160](https://github.com/baphled/software-factory/issues/160)) ([7c43fe8](https://github.com/baphled/software-factory/commit/7c43fe8efd49d1fbd6f09f6b1f2b233f6e825e15))
* **release:** move the live checkout to the new tag after a release, or say why not ([#162](https://github.com/baphled/software-factory/issues/162)) ([ae6c6ba](https://github.com/baphled/software-factory/commit/ae6c6bacbf01ecdc67ca1ae89bb62577106e2e2f))

### Bug Fixes

* **release:** treat an absent RELEASE-SETS.json as no set due ([#157](https://github.com/baphled/software-factory/issues/157)) ([33df274](https://github.com/baphled/software-factory/commit/33df274e814930a7ffb220b8049a07f5a6320007))
* **wait-merge:** merge inside a flapping admission window, stop on a merged PR ([#161](https://github.com/baphled/software-factory/issues/161)) ([2bd393f](https://github.com/baphled/software-factory/commit/2bd393fd3d52723d01e752f233bbd8d01576cdfd))

## [1.33.0](https://github.com/baphled/software-factory/compare/v1.32.0...v1.33.0) (2026-12-16)

### Features

* **ci:** stop re-running tests on a PR body edit; add a parallel local runner ([#156](https://github.com/baphled/software-factory/issues/156)) ([4e99e65](https://github.com/baphled/software-factory/commit/4e99e6521fe1a9d5bec56506199f06efa37bc394))

### Bug Fixes

* **factory:** accept a repeated software word and say the verb alone ([#155](https://github.com/baphled/software-factory/issues/155)) ([43d9913](https://github.com/baphled/software-factory/commit/43d99132a75c5d38a2911f0203ad801a2ef27261))

## [1.32.0](https://github.com/baphled/software-factory/compare/v1.31.0...v1.32.0) (2026-12-16)

### Features

* **factory:** check the evidence store in status and resume ([#153](https://github.com/baphled/software-factory/issues/153)) ([b8c33fe](https://github.com/baphled/software-factory/commit/b8c33fe97d82af541837e66a0a28bae150787032))

### Bug Fixes

* **factory:** infer the project in factory software and refuse a folder in none ([#152](https://github.com/baphled/software-factory/issues/152)) ([0657e22](https://github.com/baphled/software-factory/commit/0657e22ae31281d9cdecd55548b11b9b7fdc53db))
* **installer:** read Pi's deny rule from its guard extension ([#151](https://github.com/baphled/software-factory/issues/151)) ([9ec0afa](https://github.com/baphled/software-factory/commit/9ec0afaaa5d0baa5477c465d5bfa0a32d66af14f))

## [1.31.0](https://github.com/baphled/software-factory/compare/v1.30.0...v1.31.0) (2026-12-15)

### Features

* **factory:** add `factory software detect` and `init` ([#143](https://github.com/baphled/software-factory/issues/143)) ([64bc98b](https://github.com/baphled/software-factory/commit/64bc98b2ddee0b388d708e5fa2fd4b5b43b2f541))
* **factory:** add `factory software VERB` and the /factory slash command ([#142](https://github.com/baphled/software-factory/issues/142)) ([6ee8214](https://github.com/baphled/software-factory/commit/6ee8214ffd610f3b6536128031308fc54ae9f9f0))
* **factory:** add the plain-labels rule, its check and its profile key ([#147](https://github.com/baphled/software-factory/issues/147)) ([b889b5e](https://github.com/baphled/software-factory/commit/b889b5ed1cdc5f068e69c9a7028df86a5fbcdd9b))
* **stages:** hold every stage Check to a checkable form ([#144](https://github.com/baphled/software-factory/issues/144)) ([1dbbc83](https://github.com/baphled/software-factory/commit/1dbbc8356722d7519243c29664ecf3c2fcd2bfc8))

### Bug Fixes

* **factory:** close the detect and init findings; squash merge ([#145](https://github.com/baphled/software-factory/issues/145)) ([d13314d](https://github.com/baphled/software-factory/commit/d13314d0d6e2cfb03b16d52ea52da6629035e99a))

## [1.30.0](https://github.com/baphled/software-factory/compare/v1.29.0...v1.30.0) (2026-12-14)

### Features

* **factory:** keep this repository's evidence in Dropbox ([#140](https://github.com/baphled/software-factory/issues/140)) ([ec3da4c](https://github.com/baphled/software-factory/commit/ec3da4c0594c136eed95622dad3a2fa643eb8a03))
* **profile:** the ADR profile rule and the evidence tree (KA3) ([#141](https://github.com/baphled/software-factory/issues/141)) ([995413f](https://github.com/baphled/software-factory/commit/995413f4f92506e7427dd9c6153e1ce1cf4fc640))

## [1.29.0](https://github.com/baphled/software-factory/compare/v1.28.0...v1.29.0) (2026-12-14)

### Features

* **checks:** the ADR gate: an accepted decision is frozen (KA2a) ([#137](https://github.com/baphled/software-factory/issues/137)) ([1ef2089](https://github.com/baphled/software-factory/commit/1ef20890dc0e9598289ed064e09b967a0a14c3bb))
* **checks:** the decision log is checked and written by the ADR gate (KA2b) ([#138](https://github.com/baphled/software-factory/issues/138)) ([564b015](https://github.com/baphled/software-factory/commit/564b01528e070c314685b4377ee351d0f9fc4708))
* **profile:** the adr table and the ADR gate constants (KA2a, profile part) ([#136](https://github.com/baphled/software-factory/issues/136)) ([72b0cdd](https://github.com/baphled/software-factory/commit/72b0cddb4627db08d2a4087956cb13794c570fa9))

### Bug Fixes

* **ci:** the push workflow writes the PR body context that next requires ([#139](https://github.com/baphled/software-factory/issues/139)) ([b5e3b64](https://github.com/baphled/software-factory/commit/b5e3b64016e600a4fe66944bd98714e8085e9163))

## [1.28.0](https://github.com/baphled/software-factory/compare/v1.27.0...v1.28.0) (2026-12-13)

### Features

* **plans:** a plan written before the standard is accepted as written ([#134](https://github.com/baphled/software-factory/issues/134)) ([58e635a](https://github.com/baphled/software-factory/commit/58e635a96f6520fd2cc05280980f897ff33f3e30))

## [1.27.0](https://github.com/baphled/software-factory/compare/v1.26.0...v1.27.0) (2026-12-12)

### Features

* **checks:** dataview.py prints markdown tables with --format md ([#118](https://github.com/baphled/software-factory/issues/118)) ([08e7e11](https://github.com/baphled/software-factory/commit/08e7e11caa1709f95a7c6f23114a289bf310a504))
* **pipeline:** build and use each project's python venv ([#123](https://github.com/baphled/software-factory/issues/123)) ([df62627](https://github.com/baphled/software-factory/commit/df626272e3e6b6d9a1aa827d532c3f6c52bb3511))
* **plans:** the plan validator enforces the one plan structure ([#133](https://github.com/baphled/software-factory/issues/133)) ([5d246cb](https://github.com/baphled/software-factory/commit/5d246cb5b112bcc85d6c74d8c761aedcd99381a1))
* **profile:** the policy names the plan-approval public key (PLAN-SF-001 WM7) ([#132](https://github.com/baphled/software-factory/issues/132)) ([8b1169a](https://github.com/baphled/software-factory/commit/8b1169ac437f713d55310b75a1be080ae4f40457))
* **signers:** attest.py public-key prints the plan-approval public key ([#131](https://github.com/baphled/software-factory/issues/131)) ([46d624e](https://github.com/baphled/software-factory/commit/46d624e5b056972cd7fc9cfd9cd1b41eb0835d70))

### Bug Fixes

* **ship:** the built-in commit names the admission record in its trailer ([#129](https://github.com/baphled/software-factory/issues/129)) ([6c83a97](https://github.com/baphled/software-factory/commit/6c83a978781dd31100b891bf4c9002f8ff7b429f))

## [1.26.0](https://github.com/baphled/software-factory/compare/v1.25.0...v1.26.0) (2026-12-12)

### Features

* **factory:** set size_budget_kinds so a feat branch may add 1200 lines ([#128](https://github.com/baphled/software-factory/issues/128)) ([79abee3](https://github.com/baphled/software-factory/commit/79abee310f941d563787fd14fbea7de8da30b40a))
* **pipeline:** sign a packet's plan approval and require it when shipping ([#130](https://github.com/baphled/software-factory/issues/130)) ([735789e](https://github.com/baphled/software-factory/commit/735789e3ac12217055561631c8c000d2a7e86b9f))

## [1.25.0](https://github.com/baphled/software-factory/compare/v1.24.1...v1.25.0) (2026-12-12)

### Features

* **checks:** per-kind size budget so a feat branch may add 1200 lines ([#126](https://github.com/baphled/software-factory/issues/126)) ([9697bce](https://github.com/baphled/software-factory/commit/9697bcef52a8af6a9daa05394aaec112681317d5))
* **pipeline:** add new_packet.py, which makes a job's packet record ([#127](https://github.com/baphled/software-factory/issues/127)) ([5b20aa5](https://github.com/baphled/software-factory/commit/5b20aa5e2c183c435108496368ae2ba3eb580c7e))

## [1.24.1](https://github.com/baphled/software-factory/compare/v1.24.0...v1.24.1) (2026-12-11)

### Bug Fixes

* **publisher:** one install at a time holds a lock on the service home ([#124](https://github.com/baphled/software-factory/issues/124)) ([7391a42](https://github.com/baphled/software-factory/commit/7391a42c8f354af5c8f1f70b7fc0c4906efb4285))
* **publisher:** projects.toml is validated before every write, and --projects-repair fixes a bad project name ([#125](https://github.com/baphled/software-factory/issues/125)) ([0711542](https://github.com/baphled/software-factory/commit/071154279b3415bb8bc589fa51c2e757881b4f1c))

## [1.24.0](https://github.com/baphled/software-factory/compare/v1.23.0...v1.24.0) (2026-12-11)

### Features

* **factory:** name the work-model commands in this repository's profile ([#119](https://github.com/baphled/software-factory/issues/119)) ([bf0a5ae](https://github.com/baphled/software-factory/commit/bf0a5aee2625752e89379d0d2ae1324ac8d580fc))

### Bug Fixes

* **admission:** a required check listed in both checks and contexts is one source ([#121](https://github.com/baphled/software-factory/issues/121)) ([6648ad3](https://github.com/baphled/software-factory/commit/6648ad3db68d9ebb73ef276945d584939926d955))

## [1.23.0](https://github.com/baphled/software-factory/compare/v1.22.0...v1.23.0) (2026-12-11)

### Features

* **pipeline:** add plans_install.py, the plan installer and index ([#116](https://github.com/baphled/software-factory/issues/116)) ([fa27003](https://github.com/baphled/software-factory/commit/fa270039e546aee35dc4a16c74a9166def747f92))

### Bug Fixes

* **pipeline:** onboarding --live and --require find the project by repository and accept the publisher's own bot ([#120](https://github.com/baphled/software-factory/issues/120)) ([6f1d21c](https://github.com/baphled/software-factory/commit/6f1d21c8260eb63152be195fe9f45c0aecb53451))

## [1.22.0](https://github.com/baphled/software-factory/compare/v1.21.0...v1.22.0) (2026-12-11)

### Features

* **publisher:** set a project's hook cache with publisher_install.py --gate-cache ([#117](https://github.com/baphled/software-factory/issues/117)) ([f1b8276](https://github.com/baphled/software-factory/commit/f1b8276b433acab96c8f14747388b42adf72b3b7))

### Bug Fixes

* **admission:** this repository's profile lets the publisher read its records, and a failing worker says so ([#109](https://github.com/baphled/software-factory/issues/109)) ([081c49c](https://github.com/baphled/software-factory/commit/081c49cc82d290e63f8c900d93f95193737ddbbf))
* **admission:** this repository's result job watches the publisher, and its merge wait asks the publisher's health ([#114](https://github.com/baphled/software-factory/issues/114)) ([b503f7f](https://github.com/baphled/software-factory/commit/b503f7fd301615c049e0177e785b8edde61b9c83))

## [1.21.0](https://github.com/baphled/software-factory/compare/v1.20.1...v1.21.0) (2026-12-11)

### Features

* **checks:** add profile_compat.py, the released loader's check of the profile ([#105](https://github.com/baphled/software-factory/issues/105)) ([1af7d9e](https://github.com/baphled/software-factory/commit/1af7d9e3fd14772bf22e652e43606fa54f503e23))
* **checks:** an index must be readable as rows, and the quote pattern is linear (dataview.py in the icm gate) ([#108](https://github.com/baphled/software-factory/issues/108)) ([65531cd](https://github.com/baphled/software-factory/commit/65531cd4ddaed760cdee9dda340535b16ded8945))
* **checks:** extract the rows of a Dataview index outside Obsidian (dataview.py) ([#106](https://github.com/baphled/software-factory/issues/106)) ([1441555](https://github.com/baphled/software-factory/commit/14415556b36fb11a6a48ef6150caad5d8015592d))
* **factory:** block a profile the released loader refuses ([#107](https://github.com/baphled/software-factory/issues/107)) ([46888f0](https://github.com/baphled/software-factory/commit/46888f0f55cc19bf3e90abacebe12faa03f5db2b)), references [#105](https://github.com/baphled/software-factory/issues/105)
* **pipeline:** new-project.sh --origin pushes main and next and makes the runtime home and hooks ([#104](https://github.com/baphled/software-factory/issues/104)) ([6d45cfb](https://github.com/baphled/software-factory/commit/6d45cfb9845909f0e8497a3346e6b0be3a9c3401))

### Bug Fixes

* **publisher:** compare lists a head whose old and shadow publishers end differently ([#112](https://github.com/baphled/software-factory/issues/112)) ([cf7fb10](https://github.com/baphled/software-factory/commit/cf7fb104da53df2cfc4e70230ef2859967cc6958))
* **publisher:** the gate reads the hooks' cached records for its baseline ([#110](https://github.com/baphled/software-factory/issues/110)) ([ec699b1](https://github.com/baphled/software-factory/commit/ec699b1e1d34be585e1efe5c0644e12a29ca7eb2))

## [1.20.1](https://github.com/baphled/software-factory/compare/v1.20.0...v1.20.1) (2026-12-11)

### Bug Fixes

* **pipeline:** the onboarding check runs on FlowState; the admission monitor accepts live or shadow ([#103](https://github.com/baphled/software-factory/issues/103)) ([fa63009](https://github.com/baphled/software-factory/commit/fa63009bc8669b7ef62691a13c6cfcc99efa895c))

## [1.20.0](https://github.com/baphled/software-factory/compare/v1.19.0...v1.20.0) (2026-12-11)

### Features

* **pipeline:** onboarding checks, goes live and requires the admission checks ([#102](https://github.com/baphled/software-factory/issues/102)) ([82e8628](https://github.com/baphled/software-factory/commit/82e86285cf28d7b274fa6b26443315fa52fa7a08))

## [1.19.0](https://github.com/baphled/software-factory/compare/v1.18.0...v1.19.0) (2026-12-11)

### Features

* **checks:** numbered stage names and check-verdict first lines (icm.numbered, icm.check_globs) ([#99](https://github.com/baphled/software-factory/issues/99)) ([8be6e89](https://github.com/baphled/software-factory/commit/8be6e89aa35afd626bc380f074a47235239e5d7c))
* **pipeline:** add validate_plan.py, the factory's plan validator ([#96](https://github.com/baphled/software-factory/issues/96)) ([0b6b41a](https://github.com/baphled/software-factory/commit/0b6b41a0f145456ede29f58e2abc830b7f55a9f0))

### Bug Fixes

* **ci:** the merge admission result check through a composite action every project can call ([#101](https://github.com/baphled/software-factory/issues/101)) ([3f94d1e](https://github.com/baphled/software-factory/commit/3f94d1e7950a099b752b7a70e676591397085760))
* **pipeline:** run gates without git's repository variables ([#100](https://github.com/baphled/software-factory/issues/100)) ([707b1bb](https://github.com/baphled/software-factory/commit/707b1bbbb0df25a703a0d6e3a1c332b5588062c4))

## [1.18.0](https://github.com/baphled/software-factory/compare/v1.17.0...v1.18.0) (2026-12-11)

### Features

* **admission:** add workmodel.py, the three work-model commands ([#90](https://github.com/baphled/software-factory/issues/90)) ([3e9e799](https://github.com/baphled/software-factory/commit/3e9e7992c3a32a3bbbe658148cdbd07308a15d45))
* **checks:** cap a stage page's step in bytes (icm.step_max_bytes) ([#97](https://github.com/baphled/software-factory/issues/97)) ([093fb39](https://github.com/baphled/software-factory/commit/093fb39d5a80c908a63334bf2ba8aab69558b93a))
* **checks:** pages start with a heading and stage pages hold set lines (icm.title_globs, icm.stage_lines) ([#94](https://github.com/baphled/software-factory/issues/94)) ([52deb2b](https://github.com/baphled/software-factory/commit/52deb2bcddda89fff9b57651e2db8088c157d9ba))
* **ci:** run the merge admission result check through the factory's monitor ([#98](https://github.com/baphled/software-factory/issues/98)) ([bb7d983](https://github.com/baphled/software-factory/commit/bb7d98300947ff2d69572ea6cfdfb438222596ef))

### Bug Fixes

* **pipeline:** export the records variable before the pre-push gates ([#93](https://github.com/baphled/software-factory/issues/93)) ([692c9ab](https://github.com/baphled/software-factory/commit/692c9ab5acfe3ee54ebecbc3894446e2d0751368))
* **pipeline:** treat the shadow admission context as advisory in wait-merge ([#92](https://github.com/baphled/software-factory/issues/92)) ([7cbfdc8](https://github.com/baphled/software-factory/commit/7cbfdc8b495cde817bd919d55c6f0e4492077934))
* **publisher:** cache the reconcile gate in the service home and name a refusal's cause ([#95](https://github.com/baphled/software-factory/issues/95)) ([0c28665](https://github.com/baphled/software-factory/commit/0c28665e031a7fec500039dcb7165c321e20f5cb))

## [1.17.0](https://github.com/baphled/software-factory/compare/v1.16.0...v1.17.0) (2026-12-11)

### Features

* **checks:** cap the entry file's lines and require one-line pointer files (icm.entry_max_lines, icm.pointers) ([#91](https://github.com/baphled/software-factory/issues/91)) ([286da98](https://github.com/baphled/software-factory/commit/286da98d2ebdc0f0ee9632b6a602af7ee3585573))
* **pipeline:** add admission_onboard.py to put a project under admission ([#86](https://github.com/baphled/software-factory/issues/86)) ([f0f5fd5](https://github.com/baphled/software-factory/commit/f0f5fd5e5fe2e5dd441697baf638721f5f7ec311))
* **pipeline:** new-project.sh makes a project offline, the factory's way (core) ([#89](https://github.com/baphled/software-factory/issues/89)) ([5c0cd65](https://github.com/baphled/software-factory/commit/5c0cd654a0aa6c7be4a0e51da79bf1cd965fa142))

### Bug Fixes

* **admission:** give the policy file the reconcile keys it needs ([1bfbd6d](https://github.com/baphled/software-factory/commit/1bfbd6dbd689c19e50bf830385b4f205a2da37b4))

## [1.16.0](https://github.com/baphled/software-factory/compare/v1.15.0...v1.16.0) (2026-12-11)

### Features

* **checks:** the icm-architect skill must be a tracked dependency of the project ([#84](https://github.com/baphled/software-factory/issues/84)) ([c17084c](https://github.com/baphled/software-factory/commit/c17084c31cf24b7daf103bf85cf18bb60234954e))
* **precheck:** report a project that sets no icm.skill_dir ([#87](https://github.com/baphled/software-factory/issues/87)) ([c2b5906](https://github.com/baphled/software-factory/commit/c2b5906f8d7aac9d447499284d60e9e53d466a6d))

### Bug Fixes

* **publisher:** the merge wait asks health by repository slug, not profile name ([#88](https://github.com/baphled/software-factory/issues/88)) ([ceea659](https://github.com/baphled/software-factory/commit/ceea659f20ddb499b115efaf4b475d781a842c77))

## [1.15.0](https://github.com/baphled/software-factory/compare/v1.14.0...v1.15.0) (2026-12-11)

### Features

* **checks:** add gate_integrity, a read-only listing of weakened gates ([#71](https://github.com/baphled/software-factory/issues/71)) ([8dc5606](https://github.com/baphled/software-factory/commit/8dc560606f199ee82ce07def4851c866f389e49d))
* **checks:** index pages must be Dataview queries (icm.indexes) ([#81](https://github.com/baphled/software-factory/issues/81)) ([2c2c738](https://github.com/baphled/software-factory/commit/2c2c738600f6a843e92643db600ab8c415d8e0fb))
* **factory:** run gate_integrity in the factory's own precheck ([#79](https://github.com/baphled/software-factory/issues/79)) ([25118b0](https://github.com/baphled/software-factory/commit/25118b0506c6082c895600f2d9f21437a31a1ed9))

### Bug Fixes

* **reconcile:** accept evidence_type and plan policy keys in the config loader ([#80](https://github.com/baphled/software-factory/issues/80)) ([e339e4e](https://github.com/baphled/software-factory/commit/e339e4ec0a8ff46b500d1161f48f663616332987))

## [1.14.0](https://github.com/baphled/software-factory/compare/v1.13.0...v1.14.0) (2026-12-10)

### Features

* **profile:** give this repository an admission policy ([#78](https://github.com/baphled/software-factory/issues/78)) ([3909d93](https://github.com/baphled/software-factory/commit/3909d93021e5b23eeaba7eba7b473678058482f4))

## [1.13.0](https://github.com/baphled/software-factory/compare/v1.12.0...v1.13.0) (2026-12-10)

### Features

* **checks:** add a generic pre-push reconcile gate helper ([#74](https://github.com/baphled/software-factory/issues/74)) ([67b5b50](https://github.com/baphled/software-factory/commit/67b5b50ff6a11ba2176298c3dc8d7179f18def49))
* **checks:** add the icm gate ([#76](https://github.com/baphled/software-factory/issues/76)) ([52213a4](https://github.com/baphled/software-factory/commit/52213a4cb5efc675169ddc8debbc8cdc248a1a11))
* **factory:** run the icm gate on the factory's own tree ([#77](https://github.com/baphled/software-factory/issues/77)) ([ed775f5](https://github.com/baphled/software-factory/commit/ed775f5fe0f0bc94548c8a108f89ee9029c0d965))
* **pipeline:** enforce the pull request template with pr_body.py ([#75](https://github.com/baphled/software-factory/issues/75)) ([0b22079](https://github.com/baphled/software-factory/commit/0b22079caf06494bfcb3c8c289bcd7d9fa8e2aaa))

## [1.12.0](https://github.com/baphled/software-factory/compare/v1.11.0...v1.12.0) (2026-12-10)

### Features

* **profile:** optional icm table and importable link scan ([#73](https://github.com/baphled/software-factory/issues/73)) ([1dfc82d](https://github.com/baphled/software-factory/commit/1dfc82dd4f37ee56a0b3103be78b09c6ca9eab0d))

### Bug Fixes

* **publisher:** bind the notify socket and evidence roots, restart on --ack-policy, name a policy refusal, add the config tool ([#72](https://github.com/baphled/software-factory/issues/72)) ([080fa49](https://github.com/baphled/software-factory/commit/080fa496e9fb30f4b3af27f5b93baebe9ec55445))

## [1.11.0](https://github.com/baphled/software-factory/compare/v1.10.0...v1.11.0) (2026-12-10)

### Features

* **runner:** pin the admission publisher's dependencies with hashes ([#70](https://github.com/baphled/software-factory/issues/70)) ([6a3c76d](https://github.com/baphled/software-factory/commit/6a3c76db877b9ad9917e3813cb08d14e47d8df0c))

## [1.10.0](https://github.com/baphled/software-factory/compare/v1.9.0...v1.10.0) (2026-12-10)

### Features

* **publisher:** the signer and runner/common.py import runner.admission; wait-merge.sh asks health for the new unit ([#68](https://github.com/baphled/software-factory/issues/68)) ([c221302](https://github.com/baphled/software-factory/commit/c221302259d9c50e74b81e49059415326954ae2f))

### Bug Fixes

* **checks:** count only added lines toward the size budget ([#65](https://github.com/baphled/software-factory/issues/65)) ([6a28bf0](https://github.com/baphled/software-factory/commit/6a28bf02ed2dcf2a47f96e335c0b57546fa1d2e8))
* **gates:** let a nested --base run proceed under a factory run ([#67](https://github.com/baphled/software-factory/issues/67)) ([e0fd8fe](https://github.com/baphled/software-factory/commit/e0fd8fe969f520d2e22135f832d09ce3d53d0434))
* **publisher:** refuse at load without records.signature_domain/packet_type; wait-merge health no SIGPIPE ([#69](https://github.com/baphled/software-factory/issues/69)) ([d40d141](https://github.com/baphled/software-factory/commit/d40d1416e21b438b9a5435013da8863a1891f86d))

## [1.9.0](https://github.com/baphled/software-factory/compare/v1.8.0...v1.9.0) (2026-12-10)

### Features

* **publisher:** compare, the old and shadow publishers' final states per head (job 8d) ([#62](https://github.com/baphled/software-factory/issues/62)) ([b741d0b](https://github.com/baphled/software-factory/commit/b741d0b98c51c91ddb7c85e057ff1ea8818dbae0))
* **publisher:** the installer of a hash-checked release copy, and --ack-policy ([#60](https://github.com/baphled/software-factory/issues/60)) ([5c27244](https://github.com/baphled/software-factory/commit/5c272445f8f62b5d6170a2cf5c51a6345a15f996))
* **publisher:** the publisher's systemd user unit text, software-factory-publisher.service ([#59](https://github.com/baphled/software-factory/issues/59)) ([c0f6f7d](https://github.com/baphled/software-factory/commit/c0f6f7d27be830c3c82d2e087fbc5ba299dc4c22))
* **runner:** move local evidence, preflight and monitor into the factory: profile-driven read roots and ACTIVE path, bot logins from the profile, offline refuses ([#51](https://github.com/baphled/software-factory/issues/51)) ([a16435d](https://github.com/baphled/software-factory/commit/a16435d3af58b2c70111a0b4b778144201701589))
* **runner:** move the admission budget, publisher, review checks and config into the factory ([#40](https://github.com/baphled/software-factory/issues/40)) ([846b333](https://github.com/baphled/software-factory/commit/846b333dfabd372be650c34906c77d1b36b489bd))
* **runner:** move the GitHub and Dropbox adapters and the decision order into the factory: Dropbox unreachable is pending ([#48](https://github.com/baphled/software-factory/issues/48)) ([470d616](https://github.com/baphled/software-factory/commit/470d616903c9f3d4975b319b3c776ceb509b15b5))
* **runner:** move the local Dropbox reader into the factory: read roots from the profile, no symlink, no traversal ([#47](https://github.com/baphled/software-factory/issues/47)) ([8481b0b](https://github.com/baphled/software-factory/commit/8481b0b762cff5f309cb15ebcf00af1f650dd110))
* **runner:** move the protected set with a generic minimum, the disposition and the target resolution ([#42](https://github.com/baphled/software-factory/issues/42)) ([acd60bc](https://github.com/baphled/software-factory/commit/acd60bc49b278dc38eba1df7c2e7634a76173b0b))
* **runner:** move the reconcile gate and wiring into the factory: plan layout from the policy file, cache never under the service home ([#49](https://github.com/baphled/software-factory/issues/49)) ([6c18c40](https://github.com/baphled/software-factory/commit/6c18c4010f8ac7fea1d4569c7dd04dffb874e541))
* **runner:** move the reconcile path grammar, glob, drift class and config into the factory ([#41](https://github.com/baphled/software-factory/issues/41)) ([8e06f51](https://github.com/baphled/software-factory/commit/8e06f51f07cc520297c66e43e3d2e58bf034cdb9))
* **runner:** move the reconcile records, signed approval and sealed evidence into the factory ([#43](https://github.com/baphled/software-factory/issues/43)) ([56c46f0](https://github.com/baphled/software-factory/commit/56c46f0cbf167bf3cf2ae8590ff022814458a6a9))
* **runner:** move the reconcile runner gate into the factory: no pairing check, service-home configuration, imports nothing from the worker ([#52](https://github.com/baphled/software-factory/issues/52)) ([8bb3248](https://github.com/baphled/software-factory/commit/8bb3248cd0cddfd87b74e1b815aa3c8f6f330b3c))
* **runner:** move the reconcile scope and changed-path checks into the factory ([#46](https://github.com/baphled/software-factory/issues/46)) ([8b63d65](https://github.com/baphled/software-factory/commit/8b63d65b4779a1ecb9c39516d99620d393007af9))
* **runner:** move the tip fetch into the factory: https only, 120 s, pending on failure, read by commit id ([#44](https://github.com/baphled/software-factory/issues/44)) ([ee7e09b](https://github.com/baphled/software-factory/commit/ee7e09b484243dc1bfc507b2024727cb2a11fe15))
* **runner:** move the tree modes, changed-file binding, required checks and candidate into the factory ([#45](https://github.com/baphled/software-factory/issues/45)) ([9d354ea](https://github.com/baphled/software-factory/commit/9d354eacc47868f1251dfa0fad4b74f7877a17ff))
* **runner:** one scan of one project: tip read by commit id, policy pin, per-PR token flow ([#54](https://github.com/baphled/software-factory/issues/54)) ([c20a0e6](https://github.com/baphled/software-factory/commit/c20a0e603d200028c749a66281877c7cd02af18b))
* **runner:** the GitHub reader keeps the quota and GitHub's clock, tells a rate limit from a permission error ([#53](https://github.com/baphled/software-factory/issues/53)) ([ddf2eea](https://github.com/baphled/software-factory/commit/ddf2eea4edf20630aaf6a241fe8e5b7325e7df17))
* **runner:** the per-project worker: in-memory publish records, back-off, down and up, health.json ([#55](https://github.com/baphled/software-factory/issues/55)) ([da03bde](https://github.com/baphled/software-factory/commit/da03bde1ebbb43e3aaaf7fb2a2b2357fe9c4a603))
* **runner:** the supervisor, its heartbeat kill and restart, and the health command ([#56](https://github.com/baphled/software-factory/issues/56)) ([41b0237](https://github.com/baphled/software-factory/commit/41b0237b1bf0671d9e8426377e4aed87c722ba0b))

### Bug Fixes

* **publisher:** ExecStart imports from the release, venv completion marker, real tag-vs-commit spec ([#61](https://github.com/baphled/software-factory/issues/61)) ([b517ed4](https://github.com/baphled/software-factory/commit/b517ed41a6648fe36243f3b7761b25efc7d2b685))
* **publisher:** replay needs old and shadow in the same state; live tally; bot_login shape (job 8d review) ([#63](https://github.com/baphled/software-factory/issues/63)) ([5ff7616](https://github.com/baphled/software-factory/commit/5ff7616db3722b411943faca26c28ca9c53f99c6))
* **runner:** supervisor sd_notify (READY, WATCHDOG, STOPPING), branch check at load, -I removed ([#57](https://github.com/baphled/software-factory/issues/57)) ([6b10c38](https://github.com/baphled/software-factory/commit/6b10c386457753efd824a758e241d318fd7915f5))

## [1.8.0](https://github.com/baphled/software-factory/compare/v1.7.0...v1.8.0) (2026-12-09)

### Features

* **pipeline:** add the publisher's profile keys, size budget check and import-order check ([#36](https://github.com/baphled/software-factory/issues/36)) ([877561d](https://github.com/baphled/software-factory/commit/877561d589d61839f4eae3cca852aec5b2fd992e))
* **runner:** move the admission transport, evidence grammar, manifest and review signature into the factory ([#37](https://github.com/baphled/software-factory/issues/37)) ([3fafb17](https://github.com/baphled/software-factory/commit/3fafb1743d5b5a2b20be4377113283a04d23bf9d))
* **runner:** move the App credentials and status issuer into the factory with the shadow rule ([#39](https://github.com/baphled/software-factory/issues/39)) ([2f9536c](https://github.com/baphled/software-factory/commit/2f9536cc2010754533f249e13678ec90536d136b))

### Bug Fixes

* **pipeline:** refuse a scan report that honoured nosec comments ([#35](https://github.com/baphled/software-factory/issues/35)) ([cc56861](https://github.com/baphled/software-factory/commit/cc5686120d51bb4cd3ea0af540e48758dcebbc34))
* **pipeline:** refuse any empty option in the metadata guard ([#34](https://github.com/baphled/software-factory/issues/34)) ([e95ace6](https://github.com/baphled/software-factory/commit/e95ace67b6e4c76419e83d6333fe8c210f56fe19))

## [1.7.0](https://github.com/baphled/software-factory/compare/v1.6.0...v1.7.0) (2026-12-09)

### Features

* **pipeline:** the base-versus-head scan comparison, owned by the factory ([#31](https://github.com/baphled/software-factory/issues/31)) ([7b44cb2](https://github.com/baphled/software-factory/commit/7b44cb25df6ec99a744deacfc3d973b6023227a5))
* **pipeline:** the project metadata guard, owned by the factory ([#32](https://github.com/baphled/software-factory/issues/32)) ([b9106e2](https://github.com/baphled/software-factory/commit/b9106e24b3c30fcb8baa861b92699c38b9e01df2))

## [1.6.0](https://github.com/baphled/software-factory/compare/v1.5.2...v1.6.0) (2026-12-09)

### Features

* **pipeline:** a links checker, agent pointer files and the missing stage notes ([#27](https://github.com/baphled/software-factory/issues/27)) ([5fd6645](https://github.com/baphled/software-factory/commit/5fd6645204fde1fe018d340ddc795063d39a30b7))
* **pipeline:** run a gate's checker from the trusted base commit ([#29](https://github.com/baphled/software-factory/issues/29)) ([6d8c956](https://github.com/baphled/software-factory/commit/6d8c95659eb2560267ff2be670e44215a46189fb))
* **pipeline:** run a project's hook and CI gates from the profile ([#28](https://github.com/baphled/software-factory/issues/28)) ([fb88593](https://github.com/baphled/software-factory/commit/fb88593d783e8a21e724f19090a1f75f26fad006))
* **pipeline:** the generic delivery checks, owned by the factory ([#30](https://github.com/baphled/software-factory/issues/30)) ([647dfda](https://github.com/baphled/software-factory/commit/647dfdaa9ede5947f42727eb13885790dac44941))

## [1.5.2](https://github.com/baphled/software-factory/compare/v1.5.1...v1.5.2) (2026-12-09)

### Bug Fixes

* **pipeline:** let install.sh replace its own link to a removed script ([#26](https://github.com/baphled/software-factory/issues/26)) ([aa2c843](https://github.com/baphled/software-factory/commit/aa2c8433af1aff4dc009ed390313d452d654c361))

## [1.5.1](https://github.com/baphled/software-factory/compare/v1.5.0...v1.5.1) (2026-12-09)

## [1.5.0](https://github.com/baphled/software-factory/compare/v1.4.0...v1.5.0) (2026-12-09)

### Features

* **pipeline:** read the review roles, model, timeouts and bot from the profile ([#24](https://github.com/baphled/software-factory/issues/24)) ([e71fae6](https://github.com/baphled/software-factory/commit/e71fae61853c022a3ee9dea6c8f6a7724db8b090))

## [1.4.0](https://github.com/baphled/software-factory/compare/v1.3.0...v1.4.0) (2026-12-09)

### Features

* **pipeline:** run the profile's gates, commands, checks and branches ([#21](https://github.com/baphled/software-factory/issues/21)) ([688dd57](https://github.com/baphled/software-factory/commit/688dd570e727156045eda4a1754b1615bf52f9ec)), references [#19](https://github.com/baphled/software-factory/issues/19)

## [1.3.0](https://github.com/baphled/software-factory/compare/v1.2.0...v1.3.0) (2026-12-09)

### Features

* **signers:** run the project's plan checks as commands the profile names ([#20](https://github.com/baphled/software-factory/issues/20)) ([76e4f6d](https://github.com/baphled/software-factory/commit/76e4f6dcb5a4600ccea2796babb087c9b794b6ad))

### Bug Fixes

* **config:** name the release worktree of the live checkout's repository ([#23](https://github.com/baphled/software-factory/issues/23)) ([792f7e7](https://github.com/baphled/software-factory/commit/792f7e731a3cae3ca156817f7ca04903b2b7b5e2))

## [1.2.0](https://github.com/baphled/software-factory/compare/v1.1.4...v1.2.0) (2026-12-08)

### Features

* **pipeline:** copy a delivery's glue files from templates and read its stage from disk ([#16](https://github.com/baphled/software-factory/issues/16)) ([4be7844](https://github.com/baphled/software-factory/commit/4be7844c6181dad52d014be39a81cfbaf22d2994))
* **pipeline:** run any role's turn from the change's worktree and save what it wrote ([#17](https://github.com/baphled/software-factory/issues/17)) ([8c53660](https://github.com/baphled/software-factory/commit/8c53660159415df3509af4dd5b9f96f1058cb05f))

### Bug Fixes

* **pipeline:** close the open check findings of 8 December ([#14](https://github.com/baphled/software-factory/issues/14)) ([0ec3a05](https://github.com/baphled/software-factory/commit/0ec3a0503af283307a053a0ca735f05d1dedf274))

## [1.1.4](https://github.com/baphled/software-factory/compare/v1.1.3...v1.1.4) (2026-12-08)

### Bug Fixes

* **pipeline:** name the candidate in the seal of a record closed by a restore ([#13](https://github.com/baphled/software-factory/issues/13)) ([f884e95](https://github.com/baphled/software-factory/commit/f884e952e887cc819cc49d5cbd683d18bc4f15b0))

## [1.1.3](https://github.com/baphled/software-factory/compare/v1.1.2...v1.1.3) (2026-12-08)

### Bug Fixes

* **pipeline:** push releases with RELEASE_TOKEN and close a record on restore ([#12](https://github.com/baphled/software-factory/issues/12)) ([6075e74](https://github.com/baphled/software-factory/commit/6075e74af0afe7fd461c3320845107c3fd78f23c))

## [1.1.2](https://github.com/baphled/software-factory/compare/v1.1.1...v1.1.2) (2026-12-08)

### Bug Fixes

* **pipeline:** harden the release tool and write the release rules down ([#9](https://github.com/baphled/software-factory/issues/9)) ([2578984](https://github.com/baphled/software-factory/commit/2578984cadcc5f01c08be32ef773bbd368c6fe27))
* **pipeline:** release a branch whose protection has nothing to lift ([#11](https://github.com/baphled/software-factory/issues/11)) ([c0baa8f](https://github.com/baphled/software-factory/commit/c0baa8f8e106e74350d244fe519aa05904ccc9b6))

## [1.1.1](https://github.com/baphled/software-factory/compare/v1.1.0...v1.1.1) (2026-12-08)

### Bug Fixes

* **pipeline:** match the release workflow's name without regard to case ([#3](https://github.com/baphled/software-factory/issues/3)) ([2a5d1e0](https://github.com/baphled/software-factory/commit/2a5d1e0d6d3fe605271df735d9e1060f1e6b9388))
* **signers:** quote the home path and refuse a mismatched project home ([#4](https://github.com/baphled/software-factory/issues/4)) ([283b69e](https://github.com/baphled/software-factory/commit/283b69ef3cc0d614faef777c1229ceda2ee304bb))

## [1.1.0](https://github.com/baphled/software-factory/compare/v1.0.0...v1.1.0) (2026-12-08)

### Features

* **pipeline:** release tool in the factory, driven by the profile ([#2](https://github.com/baphled/software-factory/issues/2)) ([3861898](https://github.com/baphled/software-factory/commit/3861898f38fe2b8e48eb659d54a8b358f3f44d76))

## 1.0.0 (2026-12-08)

### Features

* **pipeline:** add FlowState's profile fixture and pin it to the scripts ([8da7739](https://github.com/baphled/software-factory/commit/8da77391edb7e4b022821f3124ade6101fd38595))
* **pipeline:** add the project profile loader and its blank fixture ([0d1d585](https://github.com/baphled/software-factory/commit/0d1d585bea97ca282d168ebf9a4c6b6d83854f90))
* **pipeline:** stop on open review conversations and on a red next ([0e3eca7](https://github.com/baphled/software-factory/commit/0e3eca7c030fac70ab6502eb092ef08b68af19e4))
* **pipeline:** tell reviewers never to read the runtime home ([b676798](https://github.com/baphled/software-factory/commit/b676798f8b24a53c5010e9a59d3c00c98410ca56))
* **pipeline:** version the delivery pipeline scripts with tests and an installer ([6609333](https://github.com/baphled/software-factory/commit/660933346e99ed33824050150eefd90729a9d96f))
* **signers:** add the plan-approval signer and its dedicated key ([b024141](https://github.com/baphled/software-factory/commit/b024141a22c6ad1561a963e9919fa088f279ea56)), references [#515](https://github.com/baphled/software-factory/issues/515)
* **signers:** read keys, config and trusted source from the project home ([2f72c16](https://github.com/baphled/software-factory/commit/2f72c1650cefa0e434d01ba2dd782470d256a80d))
* **signers:** sign against the latest origin/next, fetched every time ([c77eb9a](https://github.com/baphled/software-factory/commit/c77eb9a37688c73a6b73f3e09a82177d74cb3e41))

### Bug Fixes

* **pipeline:** keep the FlowState fixture equal to the merged factory.toml ([d9923bd](https://github.com/baphled/software-factory/commit/d9923bd5a0cb3936bd611b391b95c409b31da746)), references [#620](https://github.com/baphled/software-factory/issues/620)
* **signers:** refuse to sign non-ACCEPT verdicts or unresolved P0-P2 findings; point FLOWSTATE_SRC at a current worktree ([9468dc7](https://github.com/baphled/software-factory/commit/9468dc798b6570af6b688f27b8500f5d7e962d33))
* **signers:** run the home checks on the signing path and harden install --project ([35b034c](https://github.com/baphled/software-factory/commit/35b034c8b2f92a21b7f0ab90b8b32655828a21df))
