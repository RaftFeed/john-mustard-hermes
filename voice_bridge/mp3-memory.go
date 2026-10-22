package meowcaller

import (
 "bytes"
 "io"
 gomp3 "github.com/hajimehoshi/go-mp3"
)

// MP3Bytes uses the upstream streaming downmixer without writing call media to disk.
func MP3Bytes(data []byte)(AudioSource,error){
 dec,err:=gomp3.NewDecoder(bytes.NewReader(data));if err!=nil{return nil,err}
 res:=newDownmixResampler(dec.SampleRate(),2);buf:=make([]byte,8192);source:=&frameSource{}
 source.more=func()(bool,error){n,err:=io.ReadFull(dec,buf);if n==0{if err==io.EOF{return false,nil};return false,err};n-=n%4;if n==0{return false,nil};source.push(res.process(wavMono(buf[:n],2)));if err==io.EOF||err==io.ErrUnexpectedEOF{return len(source.pending)>=FrameSamples,nil};return true,nil};return source,nil
}
