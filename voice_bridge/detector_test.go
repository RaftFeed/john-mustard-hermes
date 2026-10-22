package main

import (
 "encoding/binary"
 "testing"
)

func TestDetectorSpeechSilenceAndReset(t *testing.T){
 d:=newDetector(0.01);silence:=make([]float32,960);speech:=make([]float32,960);for i:=range speech{speech[i]=0.2}
 for i:=0;i<30;i++{if d.push(silence)!=nil{t.Fatal("silence emitted")}}
 for i:=0;i<4;i++{if d.push(speech)!=nil{t.Fatal("speech emitted early")}}
 var got []int16;for i:=0;i<15;i++{got=d.push(silence)}
 if len(got)<4*960||len(got)>24*960{t.Fatalf("unexpected segment %d",len(got))}
 d.reset();d.push(speech);for i:=0;i<16;i++{if d.push(silence)!=nil{t.Fatal("short noise emitted")}}
 d.reset();for i:=0;i<334;i++{if a:=d.push(speech);a!=nil{if len(a)>320000{t.Fatal("audio exceeded 20 seconds")};return}};t.Fatal("long speech did not flush")
}
func TestWavClippingAndHeader(t *testing.T){
 b:=encodeWav([]int16{-32768,0,32767});if string(b[:4])!="RIFF"||string(b[8:12])!="WAVE"||binary.LittleEndian.Uint32(b[24:28])!=16000||len(b)!=50{t.Fatal("invalid wav")}
 if pcm16(-2)!=-32768||pcm16(2)!=32767{t.Fatal("clipping failed")}
}
