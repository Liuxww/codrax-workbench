/* Incremental SHA-256 in a worker: bounded memory, no upload or main-thread scan. */
const rotateHashWord=(x,n)=>(x>>>n)|(x<<(32-n));
class UploadHash {
  constructor() {
    this.h=new Uint32Array([0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19]);
    this.buffer=new Uint8Array(64);this.words=new Uint32Array(64);this.pending=0;this.length=0;
  }
  block(data,offset) {
    const w=this.words,rotate=rotateHashWord;
    for(let i=0;i<16;i++) {const p=offset+4*i;w[i]=(data[p]<<24)|(data[p+1]<<16)|(data[p+2]<<8)|data[p+3];}
    for(let i=16;i<64;i++) {const a=w[i-15],b=w[i-2];w[i]=(w[i-16]+(rotate(a,7)^rotate(a,18)^(a>>>3))+w[i-7]+(rotate(b,17)^rotate(b,19)^(b>>>10)))>>>0;}
    let [a,b,c,d,e,f,g,h]=this.h;
    for(let i=0;i<64;i++) {
      const t1=(h+(rotate(e,6)^rotate(e,11)^rotate(e,25))+((e&f)^(~e&g))+UploadHash.K[i]+w[i])>>>0;
      const t2=((rotate(a,2)^rotate(a,13)^rotate(a,22))+((a&b)^(a&c)^(b&c)))>>>0;
      h=g;g=f;f=e;e=(d+t1)>>>0;d=c;c=b;b=a;a=(t1+t2)>>>0;
    }
    const state=this.h;
    state[0]=(state[0]+a)>>>0;state[1]=(state[1]+b)>>>0;state[2]=(state[2]+c)>>>0;state[3]=(state[3]+d)>>>0;
    state[4]=(state[4]+e)>>>0;state[5]=(state[5]+f)>>>0;state[6]=(state[6]+g)>>>0;state[7]=(state[7]+h)>>>0;
  }
  update(data) {
    this.length+=data.length;let offset=0;
    if(this.pending) {
      const size=Math.min(64-this.pending,data.length);this.buffer.set(data.subarray(0,size),this.pending);
      this.pending+=size;offset=size;
      if(this.pending===64) {this.block(this.buffer,0);this.pending=0;}
    }
    while(offset+64<=data.length) {this.block(data,offset);offset+=64;}
    if(offset<data.length) {this.buffer.set(data.subarray(offset),0);this.pending=data.length-offset;}
  }
  finish() {
    const bits=this.length*8,padding=new Uint8Array(this.pending<56?64-this.pending:128-this.pending);
    padding[0]=128;const view=new DataView(padding.buffer);
    view.setUint32(padding.length-8,Math.floor(bits/4294967296));view.setUint32(padding.length-4,bits>>>0);
    this.update(padding);
    return Array.from(this.h,value=>value.toString(16).padStart(8,'0')).join('');
  }
}
UploadHash.K=new Uint32Array([
  0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
  0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
  0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
  0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
  0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
  0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
  0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
  0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2]);
self.onmessage=async event=>{
  try {
    const file=event.data.file,hash=new UploadHash();let last=0;
    for(let offset=0;offset<file.size;offset+=1048576) {
      const chunk=new Uint8Array(await file.slice(offset,offset+1048576).arrayBuffer());hash.update(chunk);
      if(Date.now()-last>150) {self.postMessage({loaded:offset+chunk.length,total:file.size});last=Date.now();}
    }
    self.postMessage({sha256:hash.finish()});
  } catch(error) {self.postMessage({error:'文件校验失败。'});}
};
