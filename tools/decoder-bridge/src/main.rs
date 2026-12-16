use slowrx::{SstvDecoder,SstvEvent,SstvMode,for_mode};
use std::{env,fs,io::{self,Read,Write},path::Path};
fn save(path:&Path,w:u32,h:u32,pixels:&[[u8;3]]) {
 let tmp=path.with_extension("tmp");let mut f=fs::File::create(&tmp).unwrap();
 write!(f,"P6\n{} {}\n255\n",w,h).unwrap();
 for p in pixels {f.write_all(p).unwrap();} drop(f);fs::rename(tmp,path).unwrap();
}
fn main(){
 let args:Vec<String>=env::args().collect();let out=Path::new(&args[1]);let rate:u32=args[2].parse().unwrap();
 let mode=match args.get(3).map(String::as_str){Some("BW24")=>SstvMode::Robot24Bw,Some("PD180")=>SstvMode::Pd180,Some("PD240")=>SstvMode::Pd240,_=>SstvMode::Pd120};
 let mut d=SstvDecoder::new(rate).unwrap();d.set_fallback_mode(Some(mode));
 let mut bytes=Vec::new();io::stdin().read_to_end(&mut bytes).unwrap();
 let mut samples:Vec<f32>=bytes.chunks_exact(4).map(|b|f32::from_le_bytes(b.try_into().unwrap())).collect();
 let real_len=samples.len();let real_seconds=samples.len() as f64/rate as f64;samples.extend(vec![0.0;(270*rate) as usize]);
 let mut pixels=Vec::new();let mut w=0;let mut h=0;let mut offset=0.;let mut n=0;let mut rows=0;let mut name=String::new();let mut assumed=false;let mut image_start=0.;let mut duration=0.;
 for (chunk_index,chunk) in samples.chunks(4096).enumerate(){
  if chunk_index*4096>=real_len && w==0 {break;}
  for event in d.process(chunk){
   match event{
    SstvEvent::VisDetected{mode,sample_offset,..}|SstvEvent::VisFallback{mode,sample_offset,..}|SstvEvent::SyncStart{mode,sample_offset}=>{
      image_start=sample_offset as f64/11025.;if image_start>real_seconds {continue;}
      let spec=for_mode(mode);duration=(spec.image_lines as f64 / if spec.channel_layout==slowrx::ChannelLayout::PdYcbcr {2.}else{1.})*spec.line_seconds;w=spec.line_pixels;h=spec.image_lines;name=spec.name.replace("-","");pixels=vec![[10,15,20];(w*h) as usize];rows=0;offset=(sample_offset as f64/11025.0-0.91).max(0.);assumed=!matches!(event,SstvEvent::VisDetected{..});
    },
    SstvEvent::UnknownVis{code,..}=>{println!("{{\"unsupported_vis\":{}}}",code);return;},
    SstvEvent::LineDecoded{line_index,pixels:line,..}=>{
      if w>0 && line_index<h {let start=(line_index*w) as usize;pixels[start..start+line.len()].copy_from_slice(&line);rows=line_index+1;}
    },
    SstvEvent::ImageComplete{image,sync_quality,partial,..}=>{
      let received=((real_seconds-image_start)/duration).clamp(0.,1.);
      if received<1. {
       let rows=(received*image.height as f64).max(0.) as usize;let mut shown=image.pixels.clone();for p in shown.iter_mut().skip(rows*image.width as usize){*p=[10,15,20];}
       save(&out.join("preview.ppm"),image.width,image.height,&shown);println!("{{\"file\":\"preview.ppm\",\"mode\":\"{}\",\"offset\":{},\"complete\":false,\"best_effort\":{},\"progress\":{}}}",name,offset,assumed,received*100.);return;
      }
      n+=1;let file=format!("decoded-{}.ppm",n);save(&out.join(&file),image.width,image.height,&image.pixels);
      println!("{{\"file\":\"{}\",\"mode\":\"{}\",\"offset\":{},\"complete\":{},\"best_effort\":{},\"sync_quality\":{},\"next_offset\":{}}}",file,name,offset,!partial&&!assumed,assumed,sync_quality.value(),image_start+duration-0.2);w=0;rows=0;
    },_=>{}
   }
  }
 }
 if w>0 && rows>0 {save(&out.join("preview.ppm"),w,h,&pixels);println!("{{\"file\":\"preview.ppm\",\"mode\":\"{}\",\"offset\":{},\"complete\":false,\"best_effort\":{},\"progress\":{}}}",name,offset,assumed,100.*rows as f64/h as f64);}
}
