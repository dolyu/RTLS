# Accuracy test (still and slow move)

Engine position of one tag vs taped ground truth. One capture file per test, so no times to note down.

```
cd crois-rtls\tools\accuracy
python accuracy.py capture --tag R1 --sec 60 --out still_P1.txt     # tag still on a taped point
python accuracy.py still still_P1.txt --true 2.00,1.50
python accuracy.py capture --tag R1 --sec 40 --out move_AB.txt      # walk the tag slowly along a taped line
python accuracy.py line move_AB.txt --from 0.50,0.50 --to 3.50,0.50
python accuracy.py capture --tag R1 --sec 60 --ranges --out noise_A.txt   # still tag, also raw anchor ranges
python accuracy.py noise noise_A.txt noise_B.txt                          # no ground truth; files side by side
```

- still: bias of the mean position, jitter sd x/y, error to the true point (median, 95 %, max), PNG with the 95 % circle.
- noise: valid %, grades, sd x/y, % of fixes > 30 cm from the median position, % of frame jumps > 30 cm,
  and per anchor raw range (before engine offsets) n / missing / mean / sd / min-max / % > 30 cm off its median (`--thr` to change 30 cm).
- line: distance of each fix from the taped line (median, 95 %, max), coverage along it, speed, jumps > 0.3 m, PNG.
Coordinates are the dashboard's (anchor layout, metres, origin A0). Start the capture first, then put the tag down / start walking.
