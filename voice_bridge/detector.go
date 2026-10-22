package main

import (
 "encoding/binary"
 "math"
)

type detector struct { threshold float64; pre []int16; samples []int16; voiced,quiet int }
func newDetector(threshold float64)*detector{return &detector{threshold:threshold}}
func(d *detector)reset(){d.pre=nil;d.samples=nil;d.voiced=0;d.quiet=0}
func pcm16(v float32)int16{if v>=1{return 32767};if v<=-1{return -32768};return int16(v*32767)}
func(d *detector)push(frame []float32)[]int16{
 pcm:=make([]int16,len(frame));var sum float64
 for i,v:=range frame{pcm[i]=pcm16(v);sum+=float64(v)*float64(v)}
 speaking:=len(frame)>0&&math.Sqrt(sum/float64(len(frame)))>=d.threshold
 if len(d.samples)==0{
  if !speaking{d.pre=append(d.pre,pcm...);if len(d.pre)>4800{d.pre=d.pre[len(d.pre)-4800:]};return nil}
  d.samples=append(d.samples,d.pre...);d.pre=nil
 }
 d.samples=append(d.samples,pcm...);if speaking{d.voiced++;d.quiet=0}else{d.quiet++}
 if d.quiet<15&&len(d.samples)<320000{return nil}
 var result []int16;if d.voiced>=4{n:=len(d.samples);if n>320000{n=320000};result=append([]int16(nil),d.samples[:n]...)};d.reset();return result
}
func encodeWav(samples []int16)[]byte{
 b:=make([]byte,44+len(samples)*2);copy(b,"RIFF");binary.LittleEndian.PutUint32(b[4:],uint32(len(b)-8));copy(b[8:],"WAVEfmt ");binary.LittleEndian.PutUint32(b[16:],16);binary.LittleEndian.PutUint16(b[20:],1);binary.LittleEndian.PutUint16(b[22:],1);binary.LittleEndian.PutUint32(b[24:],16000);binary.LittleEndian.PutUint32(b[28:],32000);binary.LittleEndian.PutUint16(b[32:],2);binary.LittleEndian.PutUint16(b[34:],16);copy(b[36:],"data");binary.LittleEndian.PutUint32(b[40:],uint32(len(samples)*2));for i,v:=range samples{binary.LittleEndian.PutUint16(b[44+i*2:],uint16(v))};return b
}
