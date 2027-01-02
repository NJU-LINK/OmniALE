# Retrieval Queries

## Q1

Find all pairs of recordings from different cameras in the same event that captured the same deer bellow. For each pair, select one shared bellow. Submit one interval of at most 4 seconds capturing that bellow in each clip and one `clock_offsets` record for the pair. Report the correction to within 0.5 seconds. The selected intervals must contain overlapping sound from that bellow after correction. In each clip, the interval must show the reported peak number of deer distinguishable at once while the selected bellow is audible. If a clip belongs to several pairs, provide evidence for the selected bellow in each pair. Include an interval only once if it serves several pairs.

## Q2

Find all recording combinations in which the same camera in the same event captured the same deer first bellowing and later rubbing its antlers repeatedly against the ground or vegetation. The actions may occur in one clip or in two clips recorded in that order. The bellow must be attributable to that deer in view.

For each combination, choose one occurrence of each action that meets these conditions. Submit one bellow interval and one antler-rubbing interval, each at most 6 seconds long. Include an interval only once if it serves several combinations.

## Q3

Report every clip and event that meets the respective conditions below. Each evidence interval must be at most 5 seconds long.

- For each **clip** that shows more distinct deer in total than are distinguishable at any one time, submit one interval containing a frame at the simultaneous peak. For each deer absent from that frame, submit a separate interval in the same clip that identifies it.
- For each **event** that shows more distinct deer in total than are distinguishable at any one time in any of its clips, submit one interval for each deer. Use any clip from the event that identifies that deer.

When a clip and its event both qualify, provide evidence for both requirements. Include an interval only once if it serves both.

## Q4

Find all pairs of recordings from the same camera in the same event where each clip shows exactly one deer and the clips show different individuals.

List the qualifying pairs in `clip_pairs`. Submit one interval of at most 5 seconds identifying the deer in each clip that belongs to at least one qualifying pair. For every clip from the same camera in which both deer from a qualifying pair are simultaneously distinguishable, submit another interval of at most 5 seconds showing them together. For a given pair of deer in a given clip, submit that joint evidence once.

## Q5

Find all recordings with a bellow during which deer are distinguishable in view but the clip's own picture and sound cannot attribute that bellow to any of those deer.

For each qualifying clip, choose one such bellow and submit an interval of at most 4 seconds in which it is recognizable. Select a frame inside that interval while the bellow is sounding. The frame must show the peak number of simultaneously distinguishable deer during that bellow. In `deer_frames`, give one point per distinguishable deer. Each point must lie within the smallest rectangle enclosing the distinguishable part of that deer.

## Q6

Find all pairs of recordings from different cameras in the same event that capture at least two of the same occasions on which a standing deer lowers its torso into a pool of water. On each occasion, both views must show the torso lowering and reaching the low position. The views together must show that part of the torso entered the water. Lowering only the head does not qualify. The animal may differ between occasions.

List the qualifying pairs in `clip_pairs`. For each occasion shared by the two clips, submit one interval per clip, at most 4 seconds long, showing the lowering movement and the resulting low position. Submit a given clip interval once if it serves more than one pair.

## Q7

Find all recordings that show exactly two distinct deer and satisfy both timing conditions within that recording. The first distinguishable time of one deer must be at least 1 second earlier than the other’s first distinguishable time. Its last distinguishable time must also be at least 1 second earlier than the other’s last distinguishable time.

Submit two intervals of at most 4 seconds per qualifying clip. The first must show the earlier deer and lie entirely before the other deer is first distinguishable. The second must show the later deer and lie entirely after the earlier deer is last distinguishable. If the two deer are ever simultaneously distinguishable, submit an additional interval of at most 1 second showing them together.

In `reversed_pairs`, list every pair of qualifying clips from the same camera in the same event that show the same two deer appearing for the first time in opposite orders.

## Q8

Find all pairs of recordings from the same camera in the same event that captured two distinct bellows by the same deer, one bellow in each clip.

List the qualifying pairs in `clip_pairs`. For each pair, submit one interval of at most 4 seconds in each clip. Each interval must establish from the picture and sound that the deer in view produced the selected bellow. Include an interval only once if it serves several pairs.
