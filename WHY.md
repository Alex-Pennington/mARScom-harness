# Why we have a harness

The quoted words are the owner's (Alex). The dates before 2026-12-26 are from the test rules of the project before the suite was split. A change that works against one of these reasons is wrong, even when the test passes.

1. **The part that a person uses must work perfectly.** "We have a harness because it's easy to have everything a human doesn't touch work perfectly. And the harness makes sure that the part that I'm going to use works perfectly, too." (2026-12-26)
2. **One script, many times.** "The reason we setup test harnesses is so we can run 1 script over and over again to test the system." One command runs the test and gives one result. (2026-11-30)
3. **It sits in the operator's seat.** It presses the keys of the station's own screens, so the owner can watch each key. It reads the tags and the text of the page and the program's API. It uses no screenshots.
4. **A step around the program is a defect in the program.** If the test needs an ssh step, a gate opened by hand, a changed file or a restart that an operator does not have, repair the program. Do not add the step to the test.
5. **It tests the program that is installed.** "the stub should be the same code as the deploy, do not maintain more then one copy of the screens." "it shouldnt be two codebases, use the actual modules". Only the far side of the program, such as the air, can be a stand-in. (2026-11-30)
6. **It finds a fault at the lowest level that can show it.** The offline tests come first, then two simulated stations, then the check of each real station, then the radios. What the radio test can find about identity and services, the simulated stations must find first. When a radio test finds such a fault, first make the simulated test show it, then repair it.
7. **It prepares its own inputs and assumes nothing.** "A test harness sets up its own inputs." (2026-11-30) "don't run the T6 test and assume that it's going to be in a certain state." (2026-12-01) The fresh setup starts from a blank station and builds the programs from source.
8. **It asks nothing during a run.** A condition that is not met stops the run at once and gives the reason. The exit code is the result. (2026-11-30)
9. **It leaves the station safe.** Test transmissions go only into dummy loads that the owner confirmed. "The station is never left answering calls after a test". (2026-11-30)
10. **It serves the program, not itself.** "this is an evolving test that can't be allowed to balloon into something that prevents project progress". A step that waits for something that it does not test is a defect in that step. (2026-12-10)
11. **It keeps the tutorials true.** A walk is a key and then the expected screen, and a tutorial step is the same. One run can test "the tutorials and the kiosk match". (2026-11-30)
