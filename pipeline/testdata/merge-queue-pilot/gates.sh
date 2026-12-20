#!/bin/sh
# The fixture's pre-push gate: a change that adds fail.txt fails it. Run in the tree under test.
test ! -f fail.txt
