import sys

blocks = []
for gb in range(1, int(sys.argv[1]) + 1):
    blocks.append(bytearray(b"x") * 2**30)
    print(gb, "GB held", flush=True)
