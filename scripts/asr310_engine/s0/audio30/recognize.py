"""Two isolated workers. No receipt, subtitle or visual input."""
import sys, subprocess, os, time
from pathlib import Path
from video_translate.asr_v2 import read_words_json, write_asr_v2_outputs, ASR_V2_VERSION
assert ASR_V2_VERSION=="2.2"
root=Path(__file__).resolve().parent
mode=sys.argv[1]
assert mode in ("v22","qwen","wh")
out=root/mode
out.mkdir(exist_ok=True)
for wav in sorted((root/"audio").glob("a??.wav")):
    start=time.monotonic()
    k=wav.stem
    dest=out/k
    if (dest/"source.asr2.srt").is_file() or dest.with_suffix(".json").is_file():continue
    if mode=="v22":
        cmd=[sys.executable,"-u","-m","video_translate.tools.transcribe_audio_v2",str(wav),"--output-dir",str(dest),"--language","korean","--device","cuda","--model-size","large-v3","--compute-type","float16"]
    else:
        exe=os.environ["QWEN_PYTHON"] if mode=="qwen" else sys.executable
        cmd=[exe,"-u","-m","video_translate.ocr4.speech",str(wav),str(dest.with_suffix(".json")),"q" if mode=="qwen" else "wh"]
    print(mode,k,"start",flush=True)
    with (out/(k+".log")).open("a") as log:
        subprocess.run(cmd,check=True,stdout=log,stderr=subprocess.STDOUT)
    if mode=="v22":
        _,words=read_words_json(dest/"words.json")
        write_asr_v2_outputs(dest,words)
    print(mode,k,round(time.monotonic()-start,1),flush=True)
