# Changelog

## [0.10.0](https://github.com/jatkeshave/skills/compare/v0.9.0...v0.10.0) (2027-01-02)


### Features

* **confluence-cloud:** add problem-driven Confluence Cloud workflow skill ([b8265cb](https://github.com/jatkeshave/skills/commit/b8265cb92251948b9dade85b819274809a827f18))
* **jira-cloud:** add problem-driven Jira Cloud workflow skill and OpenAPI parity tests ([7306a7f](https://github.com/jatkeshave/skills/commit/7306a7f3a21091bb4c5662e65bfbd4cadf4255a7))


### Bug Fixes

* **atlassian-adf:** clarify draft version.number rule and add cross-skill handoffs ([8043c16](https://github.com/jatkeshave/skills/commit/8043c164957a5bfd1ecc9a27c5fac63098c8175c))
* **jira-cloud:** use JSM start pagination parameter and enforce OpenAPI query parity ([ac844cd](https://github.com/jatkeshave/skills/commit/ac844cd710ff336318f0cb6cd65372f8ccb003a1))

## [0.9.0](https://github.com/jatkeshave/skills/compare/v0.8.0...v0.9.0) (2026-12-29)


### Features

* **code-quality:** add async/IO reliability smells, code-metrics CLI integration, and escalations (0.2.0) ([4388aae](https://github.com/jatkeshave/skills/commit/4388aae1fc749f6324218972b3b675012b7b4e0c))
* **code-quality:** add stdlib AST and cognitive complexity metrics CLI ([b6a8e93](https://github.com/jatkeshave/skills/commit/b6a8e9364bcb993a55a490577ff48434df112589))
* **code-review:** add blast-radius calibrated diff and PR review skill (0.1.0) ([ca7a0d7](https://github.com/jatkeshave/skills/commit/ca7a0d7ed8d816498a7537a0abe975c33ebd4dd0))
* **codebase-architecture:** add static module graph, SCC cycle, and depth CLI ([bda5607](https://github.com/jatkeshave/skills/commit/bda5607931faadd0d62ebb4bd53487002f20c76a))
* **codebase-architecture:** add subdir filtering and split co-change tables in git-hotspots ([8d2896f](https://github.com/jatkeshave/skills/commit/8d2896f1a6acd6f852a74ff0ad6ebd213240f61e))
* **codebase-architecture:** wire module-graph CLI, subdir hotspots, and Stage 4 handoffs (0.2.0) ([74dfdaf](https://github.com/jatkeshave/skills/commit/74dfdafed5b59cdcfe7093acd1f4a627fc9359c9))
* **modern-cpp-design:** add concurrency, memory layout, TSan gate, and POSIX refinements (0.3.0) ([f559d1d](https://github.com/jatkeshave/skills/commit/f559d1d69916705124525002cb6d81f47b18bbb1))
* **unit-test-design:** add symmetric cross-skill escalation contracts (0.2.0) ([f05cfed](https://github.com/jatkeshave/skills/commit/f05cfed36d3a6b32cbdccb22429ea5139b9b43e9))


### Bug Fixes

* resolve whole-branch review findings across concurrency, JSON, metrics, and CI gates ([05a2e95](https://github.com/jatkeshave/skills/commit/05a2e95b5f9acbab6bd258029f0c30f0ada97872))
* **tests:** preserve intraword underscores in heading anchor slugs ([6a4d862](https://github.com/jatkeshave/skills/commit/6a4d86255fc23fe1a3e4dfb1ab339e626713198d))
* **tests:** register temporary module in sys.modules for Python 3.12 dataclasses ([ce3f596](https://github.com/jatkeshave/skills/commit/ce3f596e76fffbf40fd6fa73085c3a9603bd459e))

## [0.8.0](https://github.com/jatkeshave/skills/compare/v0.7.0...v0.8.0) (2026-12-28)


### Features

* **atlassian-adf:** add Confluence stage-0, macros, wrap/unwrap, and schema sync ([#9](https://github.com/jatkeshave/skills/issues/9)) ([19b4baa](https://github.com/jatkeshave/skills/commit/19b4baa1d0a79ef713848e248eead1cde16626be))

## [0.7.0](https://github.com/jatkeshave/skills/compare/v0.6.0...v0.7.0) (2026-12-28)


### Features

* **atlassian-adf:** add shared Jira ADF v1 skill ([#7](https://github.com/jatkeshave/skills/issues/7)) ([42aa9f8](https://github.com/jatkeshave/skills/commit/42aa9f8edf732b3c4b94b74b4f344904b9eb2345))

## [0.6.0](https://github.com/jatkeshave/skills/compare/v0.5.0...v0.6.0) (2026-12-28)


### Features

* **modern-cpp-design:** add problem-to-idiom selection guide ([#5](https://github.com/jatkeshave/skills/issues/5)) ([1a21762](https://github.com/jatkeshave/skills/commit/1a21762888c99a24af2807d0f9f030da442c6931))

## [0.5.0](https://github.com/jatkeshave/skills/compare/v0.4.0...v0.5.0) (2026-12-26)


### Features

* add code-quality, codebase-architecture, and modern-cpp-design skills ([4295520](https://github.com/jatkeshave/skills/commit/4295520cb3b136e29516572ffa784b8b8b4b7b24))


### Bug Fixes

* **scripts:** satisfy Ruff lint rules in hotspot script and example tests ([be6e39c](https://github.com/jatkeshave/skills/commit/be6e39c3900d0a7080def6c5ea42eb48f67f7aed))

## [0.4.0](https://github.com/jatkeshave/skills/compare/v0.3.0...v0.4.0) (2026-12-26)


### Features

* **scripts:** add skill version helper and stdlib unit test suite ([e8783d3](https://github.com/jatkeshave/skills/commit/e8783d380a12aeb4c1f1d1017a88bab64d57afda))


### Bug Fixes

* **cd:** resolve zizmor findings in release and publish workflows ([b74deb8](https://github.com/jatkeshave/skills/commit/b74deb81a588fff1ac36cffb4d009613e2d603d4))
* **ci:** exclude vendored scripts from ruff and add dependabot cooldown ([2184098](https://github.com/jatkeshave/skills/commit/2184098c429b3cca6d17bc515330391ff90d3491))
* **scripts:** resolve Ruff lint errors in version helper and tests ([7490014](https://github.com/jatkeshave/skills/commit/749001471d4ebf0e59c0e4130c9cacda576416aa))

## [0.3.0](https://github.com/jatkeshave/skills/compare/v0.2.0...v0.3.0) (2026-12-26)


### Features

* **unit-test-design:** add portable unit test design skill ([571789c](https://github.com/jatkeshave/skills/commit/571789c846d4bdbe1eea3b26b91cd0273d42b0bc))


### Bug Fixes

* **unit-test-design:** address review CLI, coverage, and STE-100 findings ([1f79bdc](https://github.com/jatkeshave/skills/commit/1f79bdcc63994fdb731b5aa48ab07ce1d14d84ea))

## [0.2.0](https://github.com/jatkeshave/skills/compare/v0.1.0...v0.2.0) (2026-12-26)


### Features

* initialize multi-registry Agent Skills repository with CI/CD ([1e8d72a](https://github.com/jatkeshave/skills/commit/1e8d72a4686f2d8c42e2287bf005db09ebf7b730))


### Bug Fixes

* remove unsupported --exclude-mail flag from lychee ([f3111ce](https://github.com/jatkeshave/skills/commit/f3111ce7a0cceb9c874152eb241ec94b64f6c1ee))
* resolve Claude marketplace validation and PR template markdownlint ([8bcf81b](https://github.com/jatkeshave/skills/commit/8bcf81b9526239c52061f96b8acfd305248636dc))
