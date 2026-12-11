# User-testing session guide

About 30-40 minutes per tester. The facilitator runs the lab on their own machine with their own Pasqal Cloud
credentials. The tester drives. Each action sends real jobs to Pasqal Cloud, which take from a few seconds to a few
minutes depending on the queue. Waiting is part of the test: note what the tester does while waiting.

Before the session: start the lab, press **Test connection**, and run one store so the queue is warm. Note the run
ids the tester creates (Runs tab) so their results can be re-opened later.

## Tasks

**Store data**
1. Store a short word of your choice (≤ 4 characters) with the default register and key. Before it finishes: what
   do you expect a reader without the key to see?
2. When it is done, read "A reader without the key decodes". Was it what you expected?
3. Retrieve it with the key pre-filled. Then retrieve again with a different rule, or a different number of steps.
   What happened?
4. Retrieve with the right key after damaging one atom (click it). Then with drift at 2 %. Which hurt more, and how
   can you tell?
5. Switch the method to "native π-phase echo" with the edge key. Then store again with the reversible rule (1 step)
   and use the native echo. What is different?

**Token network**
6. Enter a sentence of 8-14 words. Look at which tokens are seeds; change one or two.
7. Run it with the goldilocks rule. Move the step slider. Describe how the links change.
8. Click a token and run an influence probe. Which tokens does it reach, and by which step?
9. Run the same sentence with the pxp rule, or with another layout. Compare the two networks.

## Questions after each part

- What did you think the page was showing you? Where did you hesitate?
- Which numbers did you look at, and which did you ignore?
- Was it clear what came from Pasqal Cloud and what was the exact cross-check?
- Was the waiting acceptable? What would you want to see while waiting?
- Store: did "key", "damage" and "drift" mean what you expected?
- Network: did "link", "activation" and "reach" mean what you expected? Would you trust a link you see?

## What to record

Per task: time to start the action, errors or dead ends, the run id, and the tester's words. Note any result the
tester believed was wrong, and check it against the run's exact cross-check afterwards.
