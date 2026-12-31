import os, secrets, json, hmac
from pathlib import Path
from datetime import datetime, timedelta, timezone
from hashlib import pbkdf2_hmac
from fastapi import FastAPI, Depends, HTTPException, Header, UploadFile, File
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from jose import jwt, JWTError
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import create_engine, String, Integer, Text, DateTime, ForeignKey, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker, Session

DB_URL=os.getenv("DATABASE_URL","sqlite:///./briefready.db")
engine=create_engine(DB_URL,connect_args={"check_same_thread":False} if DB_URL.startswith("sqlite") else {})
SessionLocal=sessionmaker(engine,autoflush=False,autocommit=False)
SECRET=os.getenv("JWT_SECRET","local-only-change-this-secret")
UPLOAD_DIR=Path(os.getenv("UPLOAD_DIR","./uploads")); UPLOAD_DIR.mkdir(parents=True,exist_ok=True)

class Base(DeclarativeBase): pass
class User(Base):
 __tablename__="users"
 id:Mapped[int]=mapped_column(primary_key=True)
 name:Mapped[str]=mapped_column(String(120))
 email:Mapped[str]=mapped_column(String(255),unique=True,index=True)
 password_hash:Mapped[str]=mapped_column(String(255))
class ClientAccount(Base):
 __tablename__="client_accounts"
 id:Mapped[int]=mapped_column(primary_key=True)
 name:Mapped[str]=mapped_column(String(120))
 email:Mapped[str]=mapped_column(String(255),unique=True,index=True)
 password_hash:Mapped[str]=mapped_column(String(255))
 project_id:Mapped[int]=mapped_column(ForeignKey("projects.id"),index=True)
class Project(Base):
 __tablename__="projects"
 id:Mapped[int]=mapped_column(primary_key=True)
 owner_id:Mapped[int]=mapped_column(ForeignKey("users.id"),index=True)
 name:Mapped[str]=mapped_column(String(180))
 category:Mapped[str]=mapped_column(String(100),default="Other")
 client_name:Mapped[str|None]=mapped_column(String(120),nullable=True)
 invite_code:Mapped[str]=mapped_column(String(32),unique=True,index=True)
 status:Mapped[str]=mapped_column(String(40),default="invited")
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=lambda:datetime.now(timezone.utc))
class Brief(Base):
 __tablename__="briefs"
 id:Mapped[int]=mapped_column(primary_key=True)
 project_id:Mapped[int]=mapped_column(ForeignKey("projects.id"),index=True)
 round_number:Mapped[int]=mapped_column(Integer)
 payload:Mapped[str]=mapped_column(Text)
 created_by:Mapped[str]=mapped_column(String(20))
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=lambda:datetime.now(timezone.utc))
class Submission(Base):
 __tablename__="submissions"
 id:Mapped[int]=mapped_column(primary_key=True)
 project_id:Mapped[int]=mapped_column(ForeignKey("projects.id"),index=True)
 phase:Mapped[str]=mapped_column(String(40)); part:Mapped[str]=mapped_column(String(40))
 title:Mapped[str]=mapped_column(String(180)); description:Mapped[str]=mapped_column(String(180))
 submitted_by:Mapped[str]=mapped_column(String(20))
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=lambda:datetime.now(timezone.utc))
class Message(Base):
 __tablename__="messages"
 id:Mapped[int]=mapped_column(primary_key=True)
 project_id:Mapped[int]=mapped_column(ForeignKey("projects.id"),index=True)
 role:Mapped[str]=mapped_column(String(20)); sender:Mapped[str]=mapped_column(String(120))
 body:Mapped[str]=mapped_column(String(4000))
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=lambda:datetime.now(timezone.utc))
class Event(Base):
 __tablename__="timeline_events"
 id:Mapped[int]=mapped_column(primary_key=True)
 project_id:Mapped[int]=mapped_column(ForeignKey("projects.id"),index=True)
 event_type:Mapped[str]=mapped_column(String(50)); title:Mapped[str]=mapped_column(String(180))
 description:Mapped[str]=mapped_column(String(180),default="")
 actor_role:Mapped[str]=mapped_column(String(20))
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=lambda:datetime.now(timezone.utc))
class Attachment(Base):
 __tablename__="attachments"
 id:Mapped[int]=mapped_column(primary_key=True)
 project_id:Mapped[int]=mapped_column(ForeignKey("projects.id"),index=True)
 name:Mapped[str]=mapped_column(String(255)); stored_name:Mapped[str]=mapped_column(String(255),unique=True)
 content_type:Mapped[str|None]=mapped_column(String(120),nullable=True); size:Mapped[int]=mapped_column(Integer)
 uploaded_by:Mapped[str]=mapped_column(String(20))
Base.metadata.create_all(engine)

def db():
 s=SessionLocal()
 try: yield s
 finally: s.close()
def hash_pw(p):
 salt=secrets.token_hex(16); rounds=310000
 digest=pbkdf2_hmac("sha256",p.encode(),salt.encode(),rounds).hex()
 return "pbkdf2_sha256$"+str(rounds)+"$"+salt+"$"+digest
def verify_pw(p,encoded):
 try:
  _,r,salt,expected=encoded.split("$",3)
  return hmac.compare_digest(pbkdf2_hmac("sha256",p.encode(),salt.encode(),int(r)).hex(),expected)
 except Exception: return False
def token(sub,role,project_id=None):
 return jwt.encode({"sub":str(sub),"role":role,"project_id":project_id,"exp":datetime.now(timezone.utc)+timedelta(hours=12)},SECRET,algorithm="HS256")
def identity(authorization:str|None=Header(default=None)):
 if not authorization or not authorization.startswith("Bearer "): raise HTTPException(401,"Bearer token required")
 try: return jwt.decode(authorization[7:],SECRET,algorithms=["HS256"])
 except JWTError: raise HTTPException(401,"Invalid or expired token")
def access(project_id,who,s):
 p=s.get(Project,project_id)
 if not p: raise HTTPException(404,"Project not found")
 if who["role"]=="provider" and int(who["sub"])==p.owner_id:return p
 if who["role"]=="client" and who.get("project_id")==project_id:return p
 raise HTTPException(403,"Project access denied")
def payload(p): return {"id":p.id,"name":p.name,"category":p.category,"client_name":p.client_name,"invite_code":p.invite_code,"status":p.status,"created_at":p.created_at}
def event(s,pid,kind,title,desc,role):
 s.add(Event(project_id=pid,event_type=kind,title=title,description=desc[:180],actor_role=role))

class Register(BaseModel):
 name:str=Field(min_length=2,max_length=120); email:EmailStr; password:str=Field(min_length=8,max_length=128)
class Login(BaseModel): email:EmailStr; password:str
class ClientJoin(BaseModel): name:str=Field(min_length=2,max_length=120)
class ClientRegister(BaseModel): invitation_code:str=Field(min_length=4,max_length=32); name:str=Field(min_length=2,max_length=120); email:EmailStr; password:str=Field(min_length=8,max_length=128)
class ProjectIn(BaseModel): name:str=Field(min_length=2,max_length=180); category:str="Other"; client_name:str|None=None
class BriefIn(BaseModel):
 description:str=Field(min_length=10,max_length=12000)
 problem:str|None=None; outcome:str|None=None; extra_requirements:str|None=None
 category:str|None=None; project_type:str|None=None; budget_type:str|None=None
 budget_min:int|None=None; budget_max:int|None=None; timeline:str|None=None
 complexity:str|None=None; work_arrangement:str|None=None
 deliverables:list[str]=[]; answers:list[str]=[]
class SubmissionIn(BaseModel):
 phase:str; part:str; title:str=Field(min_length=1,max_length=180); description:str=Field(min_length=1,max_length=180)
class MessageIn(BaseModel): body:str=Field(min_length=1,max_length=4000)
class EventIn(BaseModel): event_type:str="note"; title:str=Field(min_length=1,max_length=180); description:str=Field(default="",max_length=180)
class ProjectStatusIn(BaseModel): status:str=Field(min_length=2,max_length=40)

app=FastAPI(title="BriefReady API",version="0.1.0",description="Collaboration backend foundation; no AI/LLM processing is included.")
origins=os.getenv("CORS_ORIGINS","http://localhost:5173,http://127.0.0.1:5173").split(",")
app.add_middleware(CORSMiddleware,allow_origins=[x.strip() for x in origins],allow_credentials=True,allow_methods=["*"],allow_headers=["*"])

@app.get("/health")
def health(): return {"status":"ok","service":"briefready-api","ai_engine":"not_connected"}
@app.post("/api/auth/register",status_code=201)
def register(x:Register,s:Session=Depends(db)):
 email=x.email.lower()
 if s.scalar(select(User).where(User.email==email)):raise HTTPException(409,"Email already registered")
 u=User(name=x.name,email=email,password_hash=hash_pw(x.password));s.add(u);s.commit();s.refresh(u)
 return {"access_token":token(u.id,"provider"),"token_type":"bearer","role":"provider","user":{"id":u.id,"name":u.name,"email":u.email}}
@app.post("/api/auth/login")
def login(x:Login,s:Session=Depends(db)):
 u=s.scalar(select(User).where(User.email==x.email.lower()))
 if not u or not verify_pw(x.password,u.password_hash):raise HTTPException(401,"Email or password is incorrect")
 return {"access_token":token(u.id,"provider"),"token_type":"bearer","role":"provider","user":{"id":u.id,"name":u.name,"email":u.email}}
@app.post("/api/client/auth/register",status_code=201)
def client_register(x:ClientRegister,s:Session=Depends(db)):
 p=s.scalar(select(Project).where(Project.invite_code==x.invitation_code.strip().upper()))
 if not p: raise HTTPException(404,"Project invitation code not found")
 email=x.email.lower()
 if s.scalar(select(ClientAccount).where(ClientAccount.email==email)): raise HTTPException(409,"A client account with this email already exists. Please sign in.")
 u=ClientAccount(name=x.name,email=email,password_hash=hash_pw(x.password),project_id=p.id)
 p.client_name=x.name
 s.add(u);s.commit();s.refresh(u);s.refresh(p)
 return {"access_token":token(u.id,"client",p.id),"token_type":"bearer","role":"client","user":{"id":u.id,"name":u.name,"email":u.email},"project":payload(p)}
@app.post("/api/client/auth/login")
def client_login(x:Login,s:Session=Depends(db)):
 u=s.scalar(select(ClientAccount).where(ClientAccount.email==x.email.lower()))
 if not u or not verify_pw(x.password,u.password_hash): raise HTTPException(401,"Email or password is incorrect")
 p=s.get(Project,u.project_id)
 if not p: raise HTTPException(404,"Your linked project is no longer available")
 return {"access_token":token(u.id,"client",p.id),"token_type":"bearer","role":"client","user":{"id":u.id,"name":u.name,"email":u.email},"project":payload(p)}
@app.get("/api/auth/me")
def current_user(w=Depends(identity),s:Session=Depends(db)):
 if w["role"]=="provider":
  u=s.get(User,int(w["sub"]))
  if not u: raise HTTPException(401,"Provider account not found")
  return {"role":"provider","user":{"id":u.id,"name":u.name,"email":u.email}}
 if w["role"]=="client":
  pid=w.get("project_id")
  p=s.get(Project,pid) if pid else None
  if not p: raise HTTPException(401,"Client project session is invalid")
  u=s.get(ClientAccount,int(w["sub"]))\n  return {"role":"client","user":{"id":u.id if u else None,"name":u.name if u else (p.client_name or "Client"),"email":u.email if u else None},"project":payload(p)}
 raise HTTPException(401,"Unsupported session role")

@app.post("/api/projects",status_code=201)
def create_project(x:ProjectIn,w=Depends(identity),s:Session=Depends(db)):
 if w["role"]!="provider":raise HTTPException(403,"Provider access required")
 code="BR-"+secrets.token_hex(3).upper()
 p=Project(owner_id=int(w["sub"]),name=x.name,category=x.category,client_name=x.client_name,invite_code=code)
 s.add(p);s.flush();event(s,p.id,"created","Project workspace created","Invitation generated for the client","provider");s.commit();s.refresh(p)
 return payload(p)
@app.get("/api/projects")
def projects(w=Depends(identity),s:Session=Depends(db)):
 if w["role"]!="provider":raise HTTPException(403,"Provider access required")
 return [payload(p) for p in s.scalars(select(Project).where(Project.owner_id==int(w["sub"])).order_by(Project.created_at.desc())).all()]
@app.get("/api/invitations/{code}")
def invitation(code:str,s:Session=Depends(db)):
 p=s.scalar(select(Project).where(Project.invite_code==code.upper()))
 if not p:raise HTTPException(404,"Invitation not found")
 return {"project":payload(p),"requires_client_name":True}
@app.post("/api/invitations/{code}/access")
def join(code:str,x:ClientJoin,s:Session=Depends(db)):
 p=s.scalar(select(Project).where(Project.invite_code==code.upper()))
 if not p:raise HTTPException(404,"Invitation not found")
 p.client_name=x.name;event(s,p.id,"client_joined","Client joined the project",x.name,"client");s.commit()
 return {"access_token":token("client:"+str(p.id),"client",p.id),"token_type":"bearer","role":"client","project":payload(p)}
@app.get("/api/projects/{pid}")
def get_project(pid:int,w=Depends(identity),s:Session=Depends(db)):return payload(access(pid,w,s))
@app.post("/api/projects/{pid}/briefs",status_code=201)
def add_brief(pid:int,x:BriefIn,w=Depends(identity),s:Session=Depends(db)):
 p=access(pid,w,s);last=s.scalar(select(Brief.round_number).where(Brief.project_id==pid).order_by(Brief.round_number.desc()).limit(1)) or 0
 data=x.model_dump();row=Brief(project_id=pid,round_number=last+1,payload=json.dumps(data),created_by=w["role"])
 s.add(row);p.status="brief_submitted";event(s,pid,"brief_submitted","Project brief · Round "+str(last+1),"Client submitted project details",w["role"]);s.commit();s.refresh(row)
 return {"id":row.id,"round":row.round_number,"brief":data,"created_at":row.created_at}
@app.get("/api/projects/{pid}/briefs")
def briefs(pid:int,w=Depends(identity),s:Session=Depends(db)):
 access(pid,w,s);rows=s.scalars(select(Brief).where(Brief.project_id==pid).order_by(Brief.round_number)).all()
 return [{"id":r.id,"round":r.round_number,"brief":json.loads(r.payload),"created_by":r.created_by,"created_at":r.created_at} for r in rows]
@app.post("/api/projects/{pid}/submissions",status_code=201)
def add_submission(pid:int,x:SubmissionIn,w=Depends(identity),s:Session=Depends(db)):
 access(pid,w,s);r=Submission(project_id=pid,phase=x.phase,part=x.part,title=x.title,description=x.description,submitted_by=w["role"]);s.add(r)
 event(s,pid,"submission",x.phase+" · "+x.part+" — "+x.title,x.description,w["role"]);s.commit();s.refresh(r)
 return {"id":r.id,"phase":r.phase,"part":r.part,"title":r.title,"description":r.description,"submitted_by":r.submitted_by,"created_at":r.created_at}
@app.get("/api/projects/{pid}/submissions")
def submissions(pid:int,w=Depends(identity),s:Session=Depends(db)):
 access(pid,w,s);return [{"id":r.id,"phase":r.phase,"part":r.part,"title":r.title,"description":r.description,"submitted_by":r.submitted_by,"created_at":r.created_at} for r in s.scalars(select(Submission).where(Submission.project_id==pid).order_by(Submission.created_at)).all()]
@app.post("/api/projects/{pid}/messages",status_code=201)
def send_message(pid:int,x:MessageIn,w=Depends(identity),s:Session=Depends(db)):
 p=access(pid,w,s);sender=p.client_name if w["role"]=="client" else (s.get(User,int(w["sub"])).name if s.get(User,int(w["sub"])) else "Service provider");r=Message(project_id=pid,role=w["role"],sender=sender or w["role"],body=x.body.strip());s.add(r);event(s,pid,"message","New project message",x.body,w["role"]);s.commit();s.refresh(r)
 return {"id":r.id,"role":r.role,"sender":r.sender,"body":r.body,"created_at":r.created_at}
@app.get("/api/projects/{pid}/messages")
def messages(pid:int,w=Depends(identity),s:Session=Depends(db)):
 access(pid,w,s);return [{"id":r.id,"role":r.role,"sender":r.sender,"body":r.body,"created_at":r.created_at} for r in s.scalars(select(Message).where(Message.project_id==pid).order_by(Message.created_at)).all()]
@app.get("/api/projects/{pid}/timeline")
def timeline(pid:int,w=Depends(identity),s:Session=Depends(db)):
 access(pid,w,s);return [{"id":r.id,"event_type":r.event_type,"title":r.title,"description":r.description,"actor_role":r.actor_role,"created_at":r.created_at} for r in s.scalars(select(Event).where(Event.project_id==pid).order_by(Event.created_at)).all()]
@app.post("/api/projects/{pid}/timeline",status_code=201)
def add_event(pid:int,x:EventIn,w=Depends(identity),s:Session=Depends(db)):
 access(pid,w,s);r=Event(project_id=pid,event_type=x.event_type,title=x.title,description=x.description,actor_role=w["role"]);s.add(r);s.commit();s.refresh(r)
 return {"id":r.id,"event_type":r.event_type,"title":r.title,"description":r.description,"actor_role":r.actor_role,"created_at":r.created_at}
@app.post("/api/projects/{pid}/attachments",status_code=201)
async def upload(pid:int,files:list[UploadFile]=File(...),w=Depends(identity),s:Session=Depends(db)):
 access(pid,w,s);saved=[]
 for f in files:
  stored=secrets.token_hex(16)+Path(f.filename or "file").suffix.lower();dest=UPLOAD_DIR/stored;size=0
  with dest.open("wb") as out:
   while chunk:=await f.read(1024*1024):
    size+=len(chunk)
    if size>15*1024*1024:dest.unlink(missing_ok=True);raise HTTPException(413,"File exceeds 15 MB")
    out.write(chunk)
  r=Attachment(project_id=pid,name=Path(f.filename or "upload").name,stored_name=stored,content_type=f.content_type,size=size,uploaded_by=w["role"]);s.add(r);s.flush()
  saved.append({"id":r.id,"name":r.name,"content_type":r.content_type,"size_bytes":r.size})
 s.commit();return {"files":saved}
@app.get("/api/projects/{pid}/attachments")
def attachments(pid:int,w=Depends(identity),s:Session=Depends(db)):
 access(pid,w,s);return [{"id":r.id,"name":r.name,"content_type":r.content_type,"size_bytes":r.size,"uploaded_by":r.uploaded_by} for r in s.scalars(select(Attachment).where(Attachment.project_id==pid)).all()]


@app.patch("/api/projects/{pid}/status")
def update_project_status(pid:int,x:ProjectStatusIn,w=Depends(identity),s:Session=Depends(db)):
 p=access(pid,w,s)
 allowed={"invited","brief_submitted","in_progress","review","completed","on_hold"}
 if x.status not in allowed: raise HTTPException(422,"Unsupported project status")
 if w["role"]!="provider": raise HTTPException(403,"Only the provider can change project status")
 previous=p.status
 p.status=x.status
 event(s,pid,"status_changed","Project status updated",previous+" → "+x.status,w["role"])
 s.commit()
 return {"project_id":pid,"previous_status":previous,"status":p.status}

@app.get("/api/projects/{pid}/attachments/{attachment_id}/download")
def download_attachment(pid:int,attachment_id:int,w=Depends(identity),s:Session=Depends(db)):
 access(pid,w,s)
 r=s.scalar(select(Attachment).where(Attachment.id==attachment_id,Attachment.project_id==pid))
 if not r: raise HTTPException(404,"Attachment not found")
 path=UPLOAD_DIR/r.stored_name
 if not path.is_file(): raise HTTPException(404,"Stored file not found")
 return FileResponse(path,media_type=r.content_type or "application/octet-stream",filename=r.name)
