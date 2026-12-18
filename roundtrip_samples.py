"""Original, offline decision examples in the same order as the cases in roundtrip.suite."""

SAMPLES = {
    "verification-before-completion": [
        "证据 fresh 为真且 failures 为 0 时，返回 confirmed。",
        "其他情况均返回 unverified。"],
    "writing-plans": [
        "scope.systems 大于 1 时拆为多个计划，返回 split。",
        "其余返回 single。"],
    "requesting-code-review": [
        "severity 为 critical 时立即修复，返回 fix-now。",
        "important 问题在下一步前解决，返回 before-next。",
        "minor 问题记录为 log。",
        "级别不明时返回 clarify。"],
    "receiving-code-review": [
        "unclear 时返回 ask，先澄清。",
        "verified 为假时返回 verify。",
        "sound 为真时返回 implement。",
        "否则返回 push-back。"],
    "test-driven-development": [
        "error 为真或 failed 为假，返回 repair-test。",
        "expected 和 missing 都成立时返回 green。",
        "其他失败先 investigate。"],
    "using-git-worktrees": [
        "linked 且不是 submodule 时返回 reuse。",
        "consent 为 yes 时返回 create。",
        "consent 为 no 时返回 in-place。",
        "其余情况返回 ask。"],
    "systematic-debugging": [
        "tests 和 fixed 成立且 regression 不成立时返回 done。",
        "还未通过且 attempts 至少为 3 时返回 architecture。",
        "否则返回 investigate。"],
    "executing-plans": [
        "ran 为假时先 run。",
        "matched 时进入 next。",
        "specConflict 或 interfaceMismatch 时返回 revise。",
        "其他情况返回 debug。"],
    "brainstorming": [
        "small 且 approved 时返回 test-first。",
        "其他 small 变更先 show-change。",
        "尚未 chosen 时返回 choose。",
        "尚未 documented 时返回 document。",
        "尚未 approved 时返回 approve。",
        "都满足时返回 plan。"],
    "finishing-a-development-branch": [
        "failures 大于 0 时必须 stop。",
        "choice 为 keep 时保留分支，返回 keep。",
        "baseKnown 为假时返回 ask-base。",
        "localOnly 为真时返回 manual-check。",
        "detached 且 choice 为 merge 时返回 detached-options。",
        "choice 为 pr 时返回 propose-pr。",
        "choice 为 merge 时返回 propose-merge。",
        "其他情况返回 choose。"],
}

# Reviewed local inputs, UTF-8 with normalized newlines. Never publish the user's files.
HASHES = {
    "verification-before-completion":"2befe7fc55bcadaa3d97dd9e8efeb633d2561c0ebe74c5a8b17c4d9e7e4520b3",
    "writing-plans":"8b9dc99f47da6f61983203fe4dc0f47d4ca7bdb75bfe81964b2ccbf3b32e3b3b",
    "requesting-code-review":"945314838339f49893344b64a86a3efc6cefba961a369595d46d7c16ca82d331",
    "receiving-code-review":"091df1629510af1b92fc4abd6f96732ebedb4cb2c0f3457e8f2740b0504a2438",
    "test-driven-development":"64b03fce4aee5a97a93160cea8111f3ba13a17b7c001db4bd5836d67fd10705d",
    "using-git-worktrees":"6bbbcfc3efe0babb016239d0a9faa487a5dc4714e4a20f45994c19950a3ecdd0",
    "systematic-debugging":"4dde5f76c1be1fa303299b7396dfe628ea91ed46e77287886894192647ef7ea8",
    "executing-plans":"a567f05258a0613e5dce5f00c4e56a0d1be10f58278f8de0855365135890f45e",
    "brainstorming":"76fc1645fc9f1d0945e523808d7cbcc4df5edc03dfa6b634f52bc20d7f7733d3",
    "finishing-a-development-branch":"7824c297fbe22e14d21d7622c7ebdc24c23aac3e2887762586ab2de860a8f9b9",
}

# Short hashes only identify changed citations after a full-file hash mismatch.
LINE_HASHES = {
    "verification-before-completion":{32:"f5a87e136978",31:"e3c86a5929de"},
    "writing-plans":{21:"70a5100b4451"},
    "requesting-code-review":{44:"fdc1abeade82",45:"f9ef9c453b6b",46:"7da38df690b9",47:"9c02bf475b0d"},
    "receiving-code-review":{43:"d6be9bbff496",21:"5f49f7fb0ef4",24:"845b56547202",37:"a3b1268d0470"},
    "test-driven-development":{128:"b495835bda53",124:"ecb81ebe9a40",123:"1e4d9b8b99d3"},
    "using-git-worktrees":{37:"fa2c432e7d59",45:"cb22c8794a19",49:"82fa13a54ff5"},
    "systematic-debugging":{188:"ea24ca744ec2",195:"8bad67826906",194:"44668b296eb7"},
    "executing-plans":{208:"3c6e83821677",211:"01ae773919bd",214:"616d3da00d22",212:"ecbb98720dbc"},
    "brainstorming":{44:"ee04c2410484",43:"3919a32ea2cd",32:"1ae596bdaa93",34:"6c771ce9a54e",35:"58fa511184b1",36:"92c46b3626b9"},
    "finishing-a-development-branch":{33:"6c9871a85ffc",101:"b5f337985592",88:"6d7cf8ddfe02",59:"837417adc62c",
                                      106:"6a62bc3ae685",100:"45110f67d028",99:"10a89f17095e",94:"7c0251ddcac7"},
}
