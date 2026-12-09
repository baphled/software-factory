# Software Factory Changelog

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
