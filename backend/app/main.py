import os, secrets, json, hmac
from pathlib import Path
from dotenv import load_dotenv

# Load backend/.env explicitly so local Uvicorn runs receive the configured secrets.
load_dotenv(Path(__file__).resolve().parents[1] / ".env")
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
if os.getenv("APP_ENV","development").lower() == "production" and SECRET == "local-only-change-this-secret":
 raise RuntimeError("JWT_SECRET must be configured for production.")
MAX_UPLOAD_BYTES=int(os.getenv("MAX_UPLOAD_BYTES",str(15*1024*1024)))
ALLOWED_UPLOAD_SUFFIXES={".pdf",".png",".jpg",".jpeg",".webp",".txt",".md",".csv"}
UPLOAD_DIR=Path(os.getenv("UPLOAD_DIR","./uploads")); UPLOAD_DIR.mkdir(parents=True,exist_ok=True)

class Base(DeclarativeBase): pass
class User(Base):
 __tablename__="users"
 id:Mapped[int]=mapped_column(primary_key=True)
 name:Mapped[str]=mapped_column(String(120))
 email:Mapped[str]=mapped_column(String(255),unique=True,index=True)
 password_hash:Mapped[str]=mapped_column(String(255))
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
class AIAnalysis(Base):
 __tablename__="ai_analyses"
 id:Mapped[int]=mapped_column(primary_key=True)
 project_id:Mapped[int]=mapped_column(ForeignKey("projects.id"),index=True)
 request_text:Mapped[str]=mapped_column(Text)
 result_json:Mapped[str]=mapped_column(Text)
 provider:Mapped[str]=mapped_column(String(40))
 created_by:Mapped[str]=mapped_column(String(20))
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=lambda:datetime.now(timezone.utc))
class ScopeVersion(Base):
 __tablename__="scope_versions"
 id:Mapped[int]=mapped_column(primary_key=True)
 project_id:Mapped[int]=mapped_column(ForeignKey("projects.id"),index=True)
 version:Mapped[int]=mapped_column(Integer)
 snapshot_json:Mapped[str]=mapped_column(Text)
 created_by:Mapped[str]=mapped_column(String(20))
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=lambda:datetime.now(timezone.utc))
class WorkspaceSetting(Base):
 __tablename__="workspace_settings"
 id:Mapped[int]=mapped_column(primary_key=True)
 user_id:Mapped[int]=mapped_column(ForeignKey("users.id"),unique=True,index=True)
 workspace_name:Mapped[str]=mapped_column(String(160))
class DecisionEvent(Base):
 __tablename__="decision_events"
 id:Mapped[int]=mapped_column(primary_key=True)
 project_id:Mapped[int]=mapped_column(ForeignKey("projects.id"),index=True)
 analysis_id:Mapped[int|None]=mapped_column(ForeignKey("ai_analyses.id"),nullable=True)
 category:Mapped[str]=mapped_column(String(60))
 question:Mapped[str]=mapped_column(Text)
 response:Mapped[str]=mapped_column(Text)
 decision_state:Mapped[str]=mapped_column(String(20))
 created_by:Mapped[str]=mapped_column(String(20))
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=lambda:datetime.now(timezone.utc))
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
def invitation_expired(p,s):
 regenerated=s.scalar(select(Event).where(Event.project_id==p.id,Event.event_type=="invitation_regenerated").order_by(Event.id.desc()).limit(1))
 created=regenerated.created_at if regenerated else p.created_at
 if created.tzinfo is None: created=created.replace(tzinfo=timezone.utc)
 return datetime.now(timezone.utc)-created > timedelta(days=int(os.getenv("INVITATION_TTL_DAYS","30")))

def event(s,pid,kind,title,desc,role):
 s.add(Event(project_id=pid,event_type=kind,title=title,description=desc[:180],actor_role=role))

class Register(BaseModel):
 name:str=Field(min_length=2,max_length=120); email:EmailStr; password:str=Field(min_length=8,max_length=128)
class Login(BaseModel): email:EmailStr; password:str
class ClientJoin(BaseModel): name:str=Field(min_length=2,max_length=120)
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
class SettingsIn(BaseModel):
 name:str=Field(min_length=2,max_length=120)
 workspace_name:str=Field(min_length=2,max_length=160)
class DecisionEventIn(BaseModel):
 analysis_id:int|None=None
 category:str=Field(min_length=2,max_length=60)
 question:str=Field(min_length=3,max_length=2000)
 response:str=Field(min_length=1,max_length=4000)
 decision_state:str=Field(default="answered",pattern="^(answered|deferred|edited|rejected)$")

app=FastAPI(title="BriefReady API",version="0.1.0",description="BriefReady collaboration API with evidence-grounded hybrid LLM and ML clarification pipeline.")
origins=os.getenv("CORS_ORIGINS","http://localhost:5173,http://127.0.0.1:5173").split(",")
app.add_middleware(CORSMiddleware,allow_origins=[x.strip() for x in origins],allow_credentials=True,allow_methods=["*"],allow_headers=["*"])

from app.ai.llm import LLMUnavailable
from app.ai.pipeline import BriefReadyPipeline
from app.ai.schemas import AnalyseRequest
from app.ai.ingestion import extract_source_file

ai_pipeline = BriefReadyPipeline()

@app.get("/health")
def health():
 return {
  "status":"ok",
  "service":"briefready-api",
  "ai_engine":{
   "groq_configured":bool(os.getenv("GROQ_API_KEY")),
   "gemini_configured":bool(os.getenv("GEMINI_API_KEY")),
   "vision_configured":bool(os.getenv("GEMINI_API_KEY")),
   "cloud_vision_ocr_configured":bool(os.getenv("GOOGLE_APPLICATION_CREDENTIALS")),
   "ocr_available":bool(os.getenv("GOOGLE_APPLICATION_CREDENTIALS") or os.getenv("GEMINI_API_KEY")),
   "digital_pdf_extraction":"pymupdf",
   "decision_tree_ready":ai_pipeline.tree.ready,
   "decision_tree_role":"advisory_only"
  }
 }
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
@app.get("/api/settings")
def get_settings(w=Depends(identity),s:Session=Depends(db)):
 if w["role"]!="provider": raise HTTPException(403,"Provider settings are only available to providers.")
 user=s.get(User,int(w["sub"]))
 if not user: raise HTTPException(404,"Provider account not found.")
 setting=s.scalar(select(WorkspaceSetting).where(WorkspaceSetting.user_id==user.id))
 if setting is None:
  setting=WorkspaceSetting(user_id=user.id,workspace_name=user.name+"'s workspace")
  s.add(setting);s.commit();s.refresh(setting)
 return {"name":user.name,"email":user.email,"workspace_name":setting.workspace_name}
@app.patch("/api/settings")
def update_settings(x:SettingsIn,w=Depends(identity),s:Session=Depends(db)):
 if w["role"]!="provider": raise HTTPException(403,"Provider settings are only available to providers.")
 user=s.get(User,int(w["sub"]))
 if not user: raise HTTPException(404,"Provider account not found.")
 setting=s.scalar(select(WorkspaceSetting).where(WorkspaceSetting.user_id==user.id))
 if setting is None:
  setting=WorkspaceSetting(user_id=user.id,workspace_name=x.workspace_name)
  s.add(setting)
 user.name=x.name.strip()
 setting.workspace_name=x.workspace_name.strip()
 s.commit()
 return {"name":user.name,"email":user.email,"workspace_name":setting.workspace_name}
@app.post("/api/projects",status_code=201)
def create_project(x:ProjectIn,w=Depends(identity),s:Session=Depends(db)):
 if w["role"]!="provider":raise HTTPException(403,"Provider access required")
 code="BR-"+secrets.token_hex(8).upper()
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
 if invitation_expired(p,s):raise HTTPException(410,"This invitation has expired. Ask the provider to generate a new invitation.")
 return {"project":payload(p),"requires_client_name":True}
@app.post("/api/invitations/{code}/access")
def join(code:str,x:ClientJoin,s:Session=Depends(db)):
 p=s.scalar(select(Project).where(Project.invite_code==code.upper()))
 if not p:raise HTTPException(404,"Invitation not found")
 if invitation_expired(p,s):raise HTTPException(410,"This invitation has expired. Ask the provider to generate a new invitation.")
 p.client_name=x.name;event(s,p.id,"client_joined","Client joined the project",x.name,"client");s.commit()
 return {"access_token":token("client:"+str(p.id),"client",p.id),"token_type":"bearer","role":"client","project":payload(p)}
@app.get("/api/projects/{pid}")
def get_project(pid:int,w=Depends(identity),s:Session=Depends(db)):return payload(access(pid,w,s))
@app.post("/api/projects/{pid}/invitation/regenerate")
def regenerate_invitation(pid:int,w=Depends(identity),s:Session=Depends(db)):
 p=access(pid,w,s)
 if w["role"]!="provider": raise HTTPException(403,"Only the provider can regenerate an invitation.")
 p.invite_code="BR-"+secrets.token_hex(3).upper()
 event(s,pid,"invitation_regenerated","Client invitation regenerated","A new invitation code was generated; previous code is no longer valid.","provider")
 s.commit()
 return payload(p)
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
 p=access(pid,w,s);sender=p.client_name if w["role"]=="client" else "Service provider";r=Message(project_id=pid,role=w["role"],sender=sender or w["role"],body=x.body.strip());s.add(r);event(s,pid,"message","New project message",x.body,w["role"]);s.commit();s.refresh(r)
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
 access(pid,w,s)
 if not files or len(files)>5: raise HTTPException(400,"Upload between 1 and 5 files at a time.")
 saved=[]
 created_paths=[]
 for f in files:
  original=Path(f.filename or "upload").name
  suffix=Path(original).suffix.lower()
  if suffix not in ALLOWED_UPLOAD_SUFFIXES:
   raise HTTPException(415,"Unsupported file type. Allowed: PDF, PNG, JPG, WEBP, TXT, MD and CSV.")
  stored=secrets.token_hex(16)+suffix
  dest=UPLOAD_DIR/stored
  size=0
  try:
   with dest.open("wb") as out:
    while chunk:=await f.read(1024*1024):
     size+=len(chunk)
     if size>MAX_UPLOAD_BYTES: raise HTTPException(413,"File exceeds the configured upload limit.")
     out.write(chunk)
   if size==0: raise HTTPException(400,"Empty files cannot be uploaded.")
   created_paths.append(dest)
   with dest.open("rb") as check: header=check.read(16)
   valid=True
   if suffix==".pdf": valid=header.startswith(b"%PDF-")
   elif suffix==".png": valid=header.startswith(bytes([137,80,78,71,13,10,26,10]))
   elif suffix in {".jpg",".jpeg"}: valid=header.startswith(bytes([255,216,255]))
   elif suffix==".webp": valid=header.startswith(b"RIFF") and header[8:12]==b"WEBP"
   if not valid: raise HTTPException(415,"File content does not match its extension.")
   content_type={".pdf":"application/pdf",".png":"image/png",".jpg":"image/jpeg",".jpeg":"image/jpeg",".webp":"image/webp",".txt":"text/plain",".md":"text/markdown",".csv":"text/csv"}[suffix]
   r=Attachment(project_id=pid,name=original,stored_name=stored,content_type=content_type,size=size,uploaded_by=w["role"]);s.add(r);s.flush()
   saved.append({"id":r.id,"name":r.name,"content_type":r.content_type,"size_bytes":r.size})
  except Exception:
   for created in created_paths:
    created.unlink(missing_ok=True)
   dest.unlink(missing_ok=True)
   s.rollback()
   raise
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


@app.post("/api/projects/{pid}/ai/analyse")
async def analyse_project_request(pid:int,x:AnalyseRequest,w=Depends(identity),s:Session=Depends(db)):
 access(pid,w,s)
 source_segments=[]
 source_warnings=[]
 attachments=s.scalars(select(Attachment).where(Attachment.project_id==pid).order_by(Attachment.id)).all()
 for attachment in attachments:
  file_path=UPLOAD_DIR/attachment.stored_name
  if not file_path.is_file():
   source_warnings.append(attachment.name+": stored file is missing.")
   continue
  segments,warnings=extract_source_file(file_path,"attachment-"+str(attachment.id),attachment.content_type)
  source_segments.extend(segments)
  source_warnings.extend(warnings)
 try:
  result=await ai_pipeline.analyse(x,source_segments,source_warnings)
  row=AIAnalysis(project_id=pid,request_text=x.request_text,result_json=result.model_dump_json(),provider=result.provider,created_by=w["role"])
  s.add(row);s.flush()
  result.analysis_id=row.id
  row.result_json=result.model_dump_json()
  event(s,pid,"ai_analysis","AI clarification analysis completed","Generated "+str(len(result.questions))+" candidate questions",w["role"])
  s.commit()
  return result.model_dump(mode="json")
 except LLMUnavailable as exc:
  raise HTTPException(503,str(exc))
 except ValueError as exc:
  raise HTTPException(422,"AI output could not be validated: "+str(exc))


@app.get("/api/projects/{pid}/ai/history")
def ai_history(pid:int,w=Depends(identity),s:Session=Depends(db)):
 access(pid,w,s)
 rows=s.scalars(select(AIAnalysis).where(AIAnalysis.project_id==pid).order_by(AIAnalysis.created_at.desc())).all()
 return [{"id":r.id,"provider":r.provider,"created_by":r.created_by,"created_at":r.created_at,"result":json.loads(r.result_json)} for r in rows]

@app.post("/api/projects/{pid}/ai/decisions",status_code=201)
def save_ai_decision(pid:int,x:DecisionEventIn,w=Depends(identity),s:Session=Depends(db)):
 access(pid,w,s)
 if x.analysis_id is not None:
  analysis=s.scalar(select(AIAnalysis).where(AIAnalysis.id==x.analysis_id,AIAnalysis.project_id==pid))
  if not analysis: raise HTTPException(404,"AI analysis not found for this project")
 row=DecisionEvent(project_id=pid,analysis_id=x.analysis_id,category=x.category,question=x.question,response=x.response,decision_state=x.decision_state,created_by=w["role"])
 s.add(row)
 event(s,pid,"decision_"+x.decision_state,"Clarification decision · "+x.category,x.response,w["role"])
 s.commit();s.refresh(row)
 return {"id":row.id,"analysis_id":row.analysis_id,"category":row.category,"decision_state":row.decision_state,"created_at":row.created_at}


@app.get("/api/projects/{pid}/ai/decisions")
def ai_decisions(pid:int,w=Depends(identity),s:Session=Depends(db)):
 access(pid,w,s)
 rows=s.scalars(select(DecisionEvent).where(DecisionEvent.project_id==pid).order_by(DecisionEvent.created_at)).all()
 return [{"id":r.id,"analysis_id":r.analysis_id,"category":r.category,"question":r.question,"response":r.response,"decision_state":r.decision_state,"created_by":r.created_by,"created_at":r.created_at} for r in rows]

# Additive scope and adaptive-clarification endpoints.
from app.workflow import router as workflow_router
app.include_router(workflow_router)
