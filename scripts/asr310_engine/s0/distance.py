import subprocess,struct,random

def fast(a,b):
 data=struct.pack('<II',len(a),len(b))+a.encode('utf-32le')+b.encode('utf-32le')
 codes=subprocess.check_output(['./edit'],input=data).decode()
 i=j=0;ops=[]
 for code in codes:
    ops.append((code,i if code!='I' else None,j if code!='D' else None))
    if code in '=S':assert (a[i]==b[j])==(code=='=')
    i+=code!='I';j+=code!='D'
 assert (i,j)==(len(a),len(b))
 return ops
