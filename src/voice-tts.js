export async function readBoundedBody(response, limit) {
 const chunks=[];let size=0;
 for await(const chunk of response.body){size+=chunk.length;if(size>limit)throw new Error('Audio exceeds size limit');chunks.push(chunk);}
 return Buffer.concat(chunks);
}

export async function synthesizeSpeech(text,{signal,key=process.env.FISH_API_KEY,fetchFn=fetch}={}){
 if(!key)throw new Error('Fish key missing');
 const timeout=AbortSignal.timeout(25000);
 const response=await fetchFn('https://api.fish.audio/v1/tts',{
  method:'POST',redirect:'error',signal:signal?AbortSignal.any([signal,timeout]):timeout,
  headers:{Authorization:`Bearer ${key}`,'Content-Type':'application/json',model:'s2.1-pro-free'},
  body:JSON.stringify({text:String(text).replace(/[*_#`]/g,'').slice(0,1500),reference_id:'a7fe8190d9f042298c8d585418c09f2d',format:'mp3'})
 });
 if(!response.ok||!response.headers.get('content-type')?.startsWith('audio/')){await response.body?.cancel();throw new Error('Speech provider unavailable');}
 const bytes=await readBoundedBody(response,5*1024*1024);
 if(!bytes.length)throw new Error('Empty audio');return bytes;
}
