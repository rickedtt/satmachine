"""9,600 baud GFSK (G3RUH) receive modem and AX.25 deframer for recorded audio. Receive only.

Input is flat FM discriminator audio (no voice band-pass, no de-emphasis), as written by
receive.GFSKDemodulator. Output is AX.25 frames whose CRC-16/X.25 check passed. Several filter
widths and slicing levels are tried; a frame counts once however many of them decode it.
"""
import numpy as np
from scipy.signal import fftconvolve,firwin

BAUD=9600
MIN_RATE=4*BAUD          # samples per second needed to see the eye
MIN_FRAME=17             # two addresses, control, PID or data, FCS
MAX_FRAME=1100
# Receivers to try: (filter Hz, symbols averaged for the tuning offset, slicing levels relative to
# the signal amplitude). Chosen on SatNOGS recordings of MARINA, where each finds frames others miss.
RECEIVERS=((4800,400,(0.,)),(6200,100,(0.,)),(6200,400,(0.,-.15,.15)),(7500,1000,(0.,)),(9000,100,(0.,)),(9000,400,(0.,)))
FLAG=np.array([0,1,1,1,1,1,1,0],dtype=np.uint8)

def _crc_table():
    table=[]
    for value in range(256):
        for _ in range(8):value=(value>>1)^0x8408 if value&1 else value>>1
        table.append(value)
    return table
_CRC=_crc_table()

def crc16(data):
    """CRC-16/X.25 (the AX.25 frame check sequence)."""
    crc=0xFFFF
    for byte in data:crc=(crc>>8)^_CRC[(crc^byte)&0xFF]
    return crc^0xFFFF

def _smooth(x,width):
    """Centred moving average with the edges averaged over what exists."""
    width=min(width,len(x));sums=np.concatenate(([0],np.cumsum(x)))
    half=width//2;index=np.arange(len(x));low=np.maximum(index-half,0);high=np.minimum(index+width-half,len(x))
    return (sums[high]-sums[low])/(high-low)

def symbol_times(x,rate):
    """Fractional sample index of every symbol centre (feed-forward transition timing)."""
    n=np.arange(len(x));energy=np.gradient(x)**2           # peaks at transitions, half a symbol off centre
    tone=_smooth(energy*np.exp(-2j*np.pi*n*BAUD/rate),round(200*rate/BAUD))
    phase=np.unwrap(np.angle(tone))
    cycles=np.maximum.accumulate(n*BAUD/rate+phase/(2*np.pi)+.5)
    wanted=np.arange(np.ceil(cycles[0]),np.floor(cycles[-1])+1)
    return np.interp(wanted,cycles,n)

def descramble(bits):
    """G3RUH x^17+x^12+1 descrambler, then NRZI (no change is a 1). Input polarity does not matter."""
    out=bits.copy();out[12:]^=bits[:-12];out[17:]^=bits[:-17]
    data=np.ones_like(out);data[1:]=1^out[1:]^out[:-1]
    return data

def frames_from_bits(bits):
    """(bit index, frame without FCS) for every HDLC frame with a correct check sequence."""
    if len(bits)<8*MIN_FRAME+16:return []
    match=np.ones(len(bits)-7,dtype=bool)
    for i,value in enumerate(FLAG):match&=bits[i:len(bits)-7+i]==value
    flags=np.flatnonzero(match);found=[]
    for begin,end in zip(flags[:-1]+8,flags[1:]):
        if not 8*MIN_FRAME<=end-begin<=10*MAX_FRAME:continue
        text=bits[begin:end].tobytes()
        if b"\1\1\1\1\1\1" in text:continue                 # abort sequence or noise
        text=text.replace(b"\1\1\1\1\1\0",b"\1\1\1\1\1")    # remove stuffed zeros
        if len(text)%8:continue
        raw=np.packbits(np.frombuffer(text,dtype=np.uint8),bitorder="little").tobytes()
        if crc16(raw[:-2])==raw[-2]|raw[-1]<<8:found.append((int(begin),raw[:-2]))
    return found

def decode(samples,rate):
    """Sorted (seconds from the first sample, frame bytes without FCS) found in the audio."""
    if rate<MIN_RATE:raise ValueError(f"9,600 baud needs at least {MIN_RATE} Hz audio, not {rate}")
    samples=np.asarray(samples,dtype=np.float64)
    if len(samples)<rate//20:return []
    found=[]
    for cutoff,average,levels in RECEIVERS:
        x=fftconvolve(samples,firwin(int(rate/BAUD*8)|1,cutoff,fs=rate),mode="same")
        x-=_smooth(x,round(average*rate/BAUD))               # tuning error appears as an offset
        amplitude=np.sqrt(_smooth(x**2,round(400*rate/BAUD)))
        times=symbol_times(x,rate);values=np.interp(times,np.arange(len(x)),x);scale=np.interp(times,np.arange(len(x)),amplitude)
        for level in levels:
            for index,frame in frames_from_bits(descramble((values>level*scale).astype(np.uint8))):
                when=float(times[index]/rate)
                if not any(frame==other and abs(when-t)<.05 for t,other in found):found.append((when,frame))
    return sorted(found)

# ---- AX.25 ------------------------------------------------------------------
def _call(field):
    ssid=field[6]>>1&15
    return "".join(chr(b>>1) for b in field[:6]).strip()+(f"-{ssid}" if ssid else "")

def parse(frame):
    """(source, destination, information field) of an AX.25 UI frame, or None."""
    end=next((i for i in range(6,min(len(frame),70),7) if frame[i]&1),None)
    if end is None or end<13 or len(frame)<end+3 or frame[end+1]&0xEF!=0x03:return None
    try:source,destination=_call(frame[7:14]),_call(frame[:7])
    except (IndexError,ValueError):return None
    if not (source+destination).isascii():return None
    return source,destination,frame[end+3:]
