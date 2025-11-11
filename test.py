from fastapi import FastAPI, HTTPException, BackgroundTasks
from pydantic import BaseModel, Field
from typing import Optional
import asyncio
import logging
from datetime import datetime
import os
from dotenv import load_dotenv
from livekit import api
import uvicorn
import uuid
import json
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo.errors import ConnectionFailure

load_dotenv(".env.local")

LIVEKIT_URL = os.getenv("LIVEKIT_URL")
LIVEKIT_API_KEY = os.getenv("LIVEKIT_API_KEY")
LIVEKIT_API_SECRET = os.getenv("LIVEKIT_API_SECRET")
SIP_OUTBOUND_TRUNK_ID = os.getenv("SIP_OUTBOUND_TRUNK_ID")
MONGODB_URL = os.getenv("MONGODB_URL", "mongodb://localhost:27017")
MONGODB_DB_NAME = os.getenv("MONGODB_DATABASE", "emi_system")

active_calls = {}

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("voice_ai_api")

app = FastAPI(
    title="Voice AI API",
    description="API for EMI reminder and pre-disbursal verification calls",
    version="1.0.0"
)

mongo_client = None
db = None


class EMIReminderRequest(BaseModel):
    loan_id: str
    phone_number: str
    borrower_name: str
    emi_amount: float
    due_date: str
    days_remaining: int = 3
    penalty_amount: float = 300.0
    language: str = "hinglish"


class PreDisbursalRequest(BaseModel):
    loan_id: str
    phone_number: str
    applicant_name: str
    language: str = "hinglish"


class CallResponse(BaseModel):
    success: bool
    message: str
    call_id: Optional[str] = None
    loan_id: Optional[str] = None
    room_name: Optional[str] = None
    recording_enabled: bool = False
    call_type: str = "emi_reminder"
    timestamp: str
    error: Optional[str] = None


@app.on_event("startup")
async def startup_db_client():
    global mongo_client, db
    try:
        mongo_client = AsyncIOMotorClient(MONGODB_URL)
        db = mongo_client[MONGODB_DB_NAME]
        await mongo_client.admin.command('ping')
        logger.info(f"✅ [MongoDB] Connected to database: {MONGODB_DB_NAME}")
    except ConnectionFailure as e:
        logger.error(f"❌ [MongoDB] Connection failed: {e}")
        db = None


@app.on_event("shutdown")
async def shutdown_db_client():
    global mongo_client
    if mongo_client:
        mongo_client.close()
        logger.info("✅ [MongoDB] Connection closed")


def get_livekit_api():
    return api.LiveKitAPI(
        url=LIVEKIT_URL,
        api_key=LIVEKIT_API_KEY,
        api_secret=LIVEKIT_API_SECRET
    )


def get_company_name(language: str) -> str:
    company_names = {
        "hinglish": "इंडिया पी टू पी",
        "hindi": "इंडिया पी टू पी",
        "telugu": "ఇండియా పీ టు పీ",
        "tamil": "இந்தியா பி டு பி",
        "kannada": "ಇಂಡಿಯಾ ಪಿ ಟು ಪಿ",
        "english": "India P2P"
    }
    return company_names.get(language, "इंडिया पी टू पी")


class CallManager:
    
    def __init__(self, livekit_url: str, api_key: str, api_secret: str):
        self.livekit_url = livekit_url
        self.api_key = api_key
        self.api_secret = api_secret
    
    async def validate_aws_config(self):
        try:
            required_vars = ['AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY', 'BUCKET_NAME']
            missing = [var for var in required_vars if not os.getenv(var)]
            
            if missing:
                logger.warning(f"⚠️ [AWS] Missing variables: {missing}")
                return False
            
            try:
                import boto3
                s3_client = boto3.client(
                    's3',
                    region_name=os.getenv('AWS_REGION', 'us-east-1'),
                    aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID'),
                    aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY')
                )
                bucket_name = os.getenv('BUCKET_NAME')
                s3_client.head_bucket(Bucket=bucket_name)
                logger.info(f"✅ [AWS] S3 verified: {bucket_name}")
                return True
            except Exception as s3_error:
                logger.warning(f"⚠️ [AWS] S3 issue: {s3_error}")
                return False
        except ImportError:
            logger.warning(f"⚠️ [AWS] boto3 not installed")
            return False
        except Exception as e:
            logger.warning(f"⚠️ [AWS] Validation error: {e}")
            return False
    
    def get_s3_recording_url(self, recording_prefix):
        bucket_name = os.getenv('BUCKET_NAME')
        region = os.getenv('AWS_REGION', 'us-east-1')
        if not bucket_name:
            return None
        return f"https://{bucket_name}.s3.{region}.amazonaws.com/{recording_prefix}_composite.mp4"
    
    async def save_call_log(self, call_id: str, loan_id: str, log_data: dict):
        if db is None:
            logger.warning("⚠️ [MongoDB] Database not available")
            return
        try:
            collection = db["conversationRecords"]
            document = {
                "callId": call_id,
                "loanId": loan_id,
                **log_data,
                "createdAt": datetime.utcnow(),
                "updatedAt": datetime.utcnow()
            }
            await collection.insert_one(document)
            logger.info(f"✅ [MongoDB] Call log saved: {call_id}")
        except Exception as e:
            logger.error(f"❌ [MongoDB] Failed to save: {e}")
    
    async def update_call_log(self, call_id: str, update_data: dict):
        if db is None:
            return
        try:
            collection = db["conversationRecords"]
            update_data["updatedAt"] = datetime.utcnow()
            await collection.update_one(
                {"callId": call_id},
                {"$set": update_data}
            )
            logger.info(f"✅ [MongoDB] Call log updated: {call_id}")
        except Exception as e:
            logger.error(f"❌ [MongoDB] Failed to update: {e}")
    
    async def start_composite_recording(self, lk_api, room_name, recording_prefix):
        try:
            recording_request = api.RoomCompositeEgressRequest(
                room_name=room_name,
                layout="speaker-light",
                audio_only=True,
                file_outputs=[
                    api.EncodedFileOutput(
                        file_type=api.EncodedFileType.MP4,
                        filepath=f"{recording_prefix}_composite.mp4",
                        s3=api.S3Upload(
                            access_key=os.getenv('AWS_ACCESS_KEY_ID'),
                            secret=os.getenv('AWS_SECRET_ACCESS_KEY'),
                            region=os.getenv('AWS_REGION', 'us-east-1'),
                            bucket=os.getenv('BUCKET_NAME'),
                        )
                    )
                ]
            )
            response = await lk_api.egress.start_room_composite_egress(recording_request)
            logger.info(f"✅ [RECORDING] Started: {response.egress_id}")
            return response.egress_id
        except Exception as e:
            logger.error(f"❌ [RECORDING] Failed: {e}")
            return None
    
    async def wait_for_sip_participant(self, lk_api, room_name, phone_number, timeout=30):
        logger.info(f"⏳ [SIP] Waiting for {phone_number}...")
        for i in range(timeout):
            try:
                participants = await lk_api.room.list_participants(
                    api.ListParticipantsRequest(room=room_name)
                )
                sip_found = any(p.identity == phone_number for p in participants.participants)
                if sip_found:
                    logger.info(f"✅ [SIP] {phone_number} joined!")
                    return True
                if i % 5 == 0:
                    logger.info(f"⏳ [SIP] Waiting... ({len(participants.participants)} participants)")
                await asyncio.sleep(1)
            except Exception as e:
                logger.warning(f"⚠️ [SIP] Error: {e}")
                await asyncio.sleep(1)
        logger.error(f"❌ [SIP] Timeout for {phone_number}")
        return False
    
    async def cleanup_all_recordings(self, lk_api, recording_ids, call_id):
        if not lk_api or not recording_ids:
            return
        logger.info(f"🧹 [CLEANUP] Stopping {len(recording_ids)} recordings")
        for recording_id in recording_ids:
            try:
                await lk_api.egress.stop_egress(api.StopEgressRequest(egress_id=recording_id))
                logger.info(f"🛑 [CLEANUP] Stopped: {recording_id}")
            except Exception as e:
                logger.warning(f"⚠️ [CLEANUP] Failed: {e}")
    
    async def monitor_room_until_complete(self, lk_api, room_name, call_id, loan_id, initiated_at, max_duration=300):
        logger.info(f"👀 Monitoring room: {room_name}")
        for i in range(max_duration):
            try:
                rooms = await lk_api.room.list_rooms(api.ListRoomsRequest(names=[room_name]))
                if not rooms.rooms:
                    ended_at = datetime.utcnow()
                    duration_seconds = (ended_at - initiated_at).total_seconds()
                    await self.update_call_log(call_id, {
                        "endedAt": ended_at,
                        "callDurationSeconds": int(duration_seconds),
                        "callOutcome": "conversation_completed"
                    })
                    break
                room = rooms.rooms[0]
                if room.num_participants == 0:
                    ended_at = datetime.utcnow()
                    duration_seconds = (ended_at - initiated_at).total_seconds()
                    await self.update_call_log(call_id, {
                        "endedAt": ended_at,
                        "callDurationSeconds": int(duration_seconds),
                        "callOutcome": "conversation_completed"
                    })
                    break
                if i % 10 == 0:
                    logger.info(f"⏳ Room active: {room.num_participants} participants")
                await asyncio.sleep(1)
            except Exception as e:
                logger.warning(f"⚠️ Monitoring error: {e}")
                await asyncio.sleep(1)
        logger.info(f"✅ Monitoring complete: {room_name}")
    
    async def make_emi_call(self, call_id: str, loan_id: str, phone_number: str, emi_data: dict):
        room_name = f"emi-call-{call_id}"
        logger.info(f"📞 Creating EMI call room: {room_name}")
        
        all_recording_ids = []
        lk_api = None
        initiated_at = datetime.utcnow()
        
        try:
            lk_api = api.LiveKitAPI(
                url=self.livekit_url,
                api_key=self.api_key,
                api_secret=self.api_secret
            )
            
            aws_configured = await self.validate_aws_config()
            
            room_metadata = json.dumps({
                "call_id": call_id, 
                "loan_id": loan_id,
                "emi_data": emi_data,
                "phone_number": phone_number
            })
            
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            borrower_safe = emi_data['borrower_name'].replace(' ', '_').replace('/', '_')
            phone_clean = phone_number.replace('+', '').replace('-', '').replace(' ', '').replace('91', '', 1)
            recording_prefix = f"emi-calls/{timestamp}_{phone_clean}_{borrower_safe}"
            
            try:
                room_request = api.CreateRoomRequest(
                    name=room_name,
                    metadata=room_metadata,
                    empty_timeout=300,
                    max_participants=10,
                )
                await lk_api.room.create_room(room_request)
                logger.info(f"✅ Room created: {room_name}")
            except Exception as e:
                if "already exists" not in str(e).lower():
                    raise
            
            initial_log = {
                "agent": "emiReminderAgent",
                "callerType": "agent",
                "roomName": room_name,
                "phoneNumber": phone_number.replace('+91', '').replace('-', '').replace(' ', ''),
                "borrowerName": emi_data['borrower_name'],
                "applicantName": None,
                "language": emi_data.get('language', 'hinglish'),
                "companyName": get_company_name(emi_data.get('language', 'hinglish')),
                "initiatedAt": initiated_at,
                "ringingAt": None,
                "answeredAt": None,
                "endedAt": None,
                "sipCallId": None,
                "participantId": None,
                "sipStatus": None,
                "sipStatusCode": None,
                "sipErrorMessage": None,
                "recordingEnabled": aws_configured,
                "recordingUrl": None,
                "egressId": None,
                "callSuccessful": None,
                "callStatus": "initiated",
                "callOutcome": "initiated",
                "disconnectReason": None,
                "fullTranscript": [],
                "transcriptLength": 0,
                "conversationSummary": None,
                "payloadData": {
                    "loanId": loan_id,
                    "phoneNumber": phone_number.replace('+91', '').replace('-', '').replace(' ', ''),
                    "borrowerName": emi_data['borrower_name'],
                    "emiAmount": emi_data.get('emi_amount'),
                    "dueDate": emi_data.get('due_date'),
                    "daysRemaining": emi_data.get('days_remaining'),
                    "penaltyAmount": emi_data.get('penalty_amount'),
                    "language": emi_data.get('language', 'hinglish'),
                    "currentDate": emi_data.get('current_date'),
                    "currentDay": emi_data.get('current_day')
                },
                "actionableItems": {
                    "type": "emi_follow_up",
                    "needsFollowUp": False,
                    "paymentCommitted": False,
                    "claimedAlreadyPaid": False,
                    "commitmentDate": None,
                    "paymentMethod": None,
                    "priority": "pending",
                    "nextAction": "await_completion",
                    "followUpDate": None,
                    "userAcknowledged": False,
                    "callCompleted": False,
                    "userHasPaid": False,
                    "userWillPay": False
                },
                "agentVersion": "1.0-optimized",
                "preDisbursalCall": False,
                "participants": {}
            }
            await self.save_call_log(call_id, loan_id, initial_log)
            
            try:
                dispatch_lk_api = api.LiveKitAPI(self.livekit_url, self.api_key, self.api_secret)
                await dispatch_lk_api.agent_dispatch.create_dispatch(
                    api.CreateAgentDispatchRequest(
                        room=room_name,
                        agent_name="emi-reminder-agent",
                        metadata=room_metadata,
                    )
                )
                await dispatch_lk_api.aclose()
                logger.info(f"✅ Agent dispatched")
            except Exception as e:
                logger.warning(f"⚠️ Agent dispatch failed: {e}")
            
            await asyncio.sleep(2)
            
            ringing_at = datetime.utcnow()
            
            try:
                sip_response = await lk_api.sip.create_sip_participant(
                    api.CreateSIPParticipantRequest(
                        room_name=room_name,
                        sip_trunk_id=SIP_OUTBOUND_TRUNK_ID,
                        sip_call_to=phone_number,
                        participant_identity=phone_number,
                        participant_name=f"EMI-{emi_data['borrower_name']}",
                        wait_until_answered=True,
                    )
                )
                
                answered_at = datetime.utcnow()
                logger.info(f"✅ SIP call answered")
                
                await self.update_call_log(call_id, {
                    "ringingAt": ringing_at,
                    "answeredAt": answered_at,
                    "sipCallId": sip_response.sip_call_id,
                    "participantId": sip_response.participant_id,
                    "sipStatus": "ANSWERED",
                    "sipStatusCode": "200",
                    "callOutcome": "ringing"
                })
            except Exception as sip_error:
                logger.error(f"❌ SIP call failed: {sip_error}")
                await self.update_call_log(call_id, {
                    "ringingAt": ringing_at,
                    "sipStatus": "FAILED",
                    "sipErrorMessage": str(sip_error),
                    "callOutcome": "failed",
                    "endedAt": datetime.utcnow()
                })
                raise
            
            sip_joined = await self.wait_for_sip_participant(lk_api, room_name, phone_number)
            if not sip_joined:
                raise Exception("SIP participant failed to join")
            
            if aws_configured:
                recording_id = await self.start_composite_recording(lk_api, room_name, recording_prefix)
                if recording_id:
                    all_recording_ids.append(recording_id)
                    recording_url = self.get_s3_recording_url(recording_prefix)
                    print("recording_url:",recording_url)
                    await self.update_call_log(call_id, {
                        "egressId": recording_id,
                        "recordingUrl": recording_url
                    })
            
            active_calls[call_id].update({
                "status": "connected",
                "room_name": room_name
            })
            
            await self.monitor_room_until_complete(lk_api, room_name, call_id, loan_id, initiated_at)
            
        except Exception as e:
            logger.error(f"❌ EMI call failed: {e}")
            active_calls[call_id]["status"] = "failed"
            active_calls[call_id]["error"] = str(e)
            await self.cleanup_all_recordings(lk_api, all_recording_ids, call_id)
            raise
        finally:
            if lk_api:
                await lk_api.aclose()
    
    async def make_predisbursal_call(self, call_id: str, loan_id: str, phone_number: str, predisbursal_data: dict):
        room_name = f"predisbursal-call-{call_id}"
        logger.info(f"📞 Creating Pre-Disbursal call room: {room_name}")
        
        all_recording_ids = []
        lk_api = None
        initiated_at = datetime.utcnow()
        
        try:
            lk_api = api.LiveKitAPI(
                url=self.livekit_url,
                api_key=self.api_key,
                api_secret=self.api_secret
            )
            
            aws_configured = await self.validate_aws_config()
            
            room_metadata = json.dumps({
                "call_id": call_id, 
                "loan_id": loan_id,
                "predisbursal_data": predisbursal_data,
                "phone_number": phone_number
            })
            
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            applicant_safe = predisbursal_data['applicant_name'].replace(' ', '_').replace('/', '_')
            phone_clean = phone_number.replace('+', '').replace('-', '').replace(' ', '').replace('91', '', 1)
            recording_prefix = f"predisbursal-calls/{timestamp}_{phone_clean}_{applicant_safe}"
            
            try:
                room_request = api.CreateRoomRequest(
                    name=room_name,
                    metadata=room_metadata,
                    empty_timeout=300,
                    max_participants=10,
                )
                await lk_api.room.create_room(room_request)
                logger.info(f"✅ Room created: {room_name}")
            except Exception as e:
                if "already exists" not in str(e).lower():
                    raise
            
            initial_log = {
                "agent": "preDisbursalAgent",
                "callerType": "agent",
                "roomName": room_name,
                "phoneNumber": phone_number.replace('+91', '').replace('-', '').replace(' ', ''),
                "borrowerName": None,
                "applicantName": predisbursal_data['applicant_name'],
                "language": predisbursal_data.get('language', 'hinglish'),
                "companyName": get_company_name(predisbursal_data.get('language', 'hinglish')),
                "initiatedAt": initiated_at,
                "ringingAt": None,
                "answeredAt": None,
                "endedAt": None,
                "sipCallId": None,
                "participantId": None,
                "sipStatus": None,
                "sipStatusCode": None,
                "sipErrorMessage": None,
                "recordingEnabled": aws_configured,
                "recordingUrl": None,
                "egressId": None,
                "callSuccessful": None,
                "callStatus": "initiated",
                "callOutcome": "initiated",
                "disconnectReason": None,
                "fullTranscript": [],
                "transcriptLength": 0,
                "conversationSummary": None,
                "payloadData": {
                    "loanId": loan_id,
                    "phoneNumber": phone_number.replace('+91', '').replace('-', '').replace(' ', ''),
                    "applicantName": predisbursal_data['applicant_name'],
                    "language": predisbursal_data.get('language', 'hinglish')
                },
                "actionableItems": {
                    "type": "predisbursal_verification",
                    "verificationComplete": False,
                    "allQuestionsAnswered": False,
                    "priority": "pending",
                    "nextAction": "await_completion",
                    "loanAppliedConfirmed": None,
                    "occupationType": None,
                    "occupationDuration": None,
                    "monthlyIncome": None,
                    "loanPurpose": None,
                    "familyMembers": None,
                    "earningMembers": None,
                    "verificationCompleted": False,
                    "callTerminatedEarly": False,
                    "terminationReason": None
                },
                "agentVersion": "1.0-predisbursal",
                "preDisbursalCall": True,
                "participants": {}
            }
            await self.save_call_log(call_id, loan_id, initial_log)
            
            try:
                dispatch_lk_api = api.LiveKitAPI(self.livekit_url, self.api_key, self.api_secret)
                await dispatch_lk_api.agent_dispatch.create_dispatch(
                    api.CreateAgentDispatchRequest(
                        room=room_name,
                        agent_name="predisbursal-agent",
                        metadata=room_metadata,
                    )
                )
                await dispatch_lk_api.aclose()
                logger.info(f"✅ Pre-disbursal agent dispatched")
            except Exception as e:
                logger.warning(f"⚠️ Agent dispatch failed: {e}")
            
            await asyncio.sleep(2)
            
            ringing_at = datetime.utcnow()
            
            try:
                sip_response = await lk_api.sip.create_sip_participant(
                    api.CreateSIPParticipantRequest(
                        room_name=room_name,
                        sip_trunk_id=SIP_OUTBOUND_TRUNK_ID,
                        sip_call_to=phone_number,
                        participant_identity=phone_number,
                        participant_name=f"PreDisbursal-{predisbursal_data['applicant_name']}",
                        wait_until_answered=True,
                    )
                )
                
                answered_at = datetime.utcnow()
                logger.info(f"✅ SIP call answered")
                
                await self.update_call_log(call_id, {
                    "ringingAt": ringing_at,
                    "answeredAt": answered_at,
                    "sipCallId": sip_response.sip_call_id,
                    "participantId": sip_response.participant_id,
                    "sipStatus": "ANSWERED",
                    "sipStatusCode": "200",
                    "callOutcome": "ringing"
                })
            except Exception as sip_error:
                logger.error(f"❌ SIP call failed: {sip_error}")
                await self.update_call_log(call_id, {
                    "ringingAt": ringing_at,
                    "sipStatus": "FAILED",
                    "sipErrorMessage": str(sip_error),
                    "callOutcome": "failed",
                    "endedAt": datetime.utcnow()
                })
                raise
            
            sip_joined = await self.wait_for_sip_participant(lk_api, room_name, phone_number)
            if not sip_joined:
                raise Exception("SIP participant failed to join")
            
            if aws_configured:
                recording_id = await self.start_composite_recording(lk_api, room_name, recording_prefix)
                if recording_id:
                    all_recording_ids.append(recording_id)
                    recording_url = self.get_s3_recording_url(recording_prefix)
                    await self.update_call_log(call_id, {
                        "egressId": recording_id,
                        "recordingUrl": recording_url
                    })
            
            active_calls[call_id].update({
                "status": "connected",
                "room_name": room_name
            })
            
            await self.monitor_room_until_complete(lk_api, room_name, call_id, loan_id, initiated_at)
            
        except Exception as e:
            logger.error(f"❌ Pre-disbursal call failed: {e}")
            active_calls[call_id]["status"] = "failed"
            active_calls[call_id]["error"] = str(e)
            await self.cleanup_all_recordings(lk_api, all_recording_ids, call_id)
            raise
        finally:
            if lk_api:
                await lk_api.aclose()


@app.get("/")
async def root():
    return {
        "status": "healthy",
        "service": "Voice AI API",
        "version": "1.0.0",
        "mongodb": "connected" if db else "disconnected"
    }


@app.post("/api/v1/emi-reminder/call", response_model=CallResponse)
async def initiate_emi_reminder_call(request: EMIReminderRequest, background_tasks: BackgroundTasks):
    try:
        call_id = str(uuid.uuid4())
        emi_data = {
            "language": request.language,
            "borrower_name": request.borrower_name,
            "emi_amount": request.emi_amount,
            "due_date": request.due_date,
            "days_remaining": request.days_remaining,
            "penalty_amount": request.penalty_amount,
            "current_date": datetime.now().strftime("%d-%m-%Y"),
            "current_day": datetime.now().strftime("%A, %B %d, %Y"),
        }
        
        active_calls[call_id] = {
            "status": "initiating",
            "call_type": "emi_reminder",
            "loan_id": request.loan_id,
            "phone_number": request.phone_number
        }
        
        call_manager = CallManager(LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET)
        background_tasks.add_task(
            call_manager.make_emi_call,
            call_id,
            request.loan_id,
            request.phone_number,
            emi_data
        )
        
        return CallResponse(
            success=True,
            message="EMI reminder call initiated",
            call_id=call_id,
            loan_id=request.loan_id,
            room_name=f"emi-call-{call_id}",
            call_type="emi_reminder",
            timestamp=datetime.now().isoformat()
        )
    except Exception as e:
        return CallResponse(
            success=False,
            message="Failed to initiate call",
            call_type="emi_reminder",
            timestamp=datetime.now().isoformat(),
            error=str(e)
        )


@app.post("/api/v1/predisbursal/call", response_model=CallResponse)
async def initiate_predisbursal_call(request: PreDisbursalRequest, background_tasks: BackgroundTasks):
    try:
        call_id = str(uuid.uuid4())
        predisbursal_data = {
            "language": request.language,
            "applicant_name": request.applicant_name,
            "phone_number": request.phone_number,
            "loan_id": request.loan_id,
            "current_date": datetime.now().strftime("%d-%m-%Y"),
            "current_day": datetime.now().strftime("%A, %B %d, %Y"),
            "company_name": get_company_name(request.language)
        }
        
        active_calls[call_id] = {
            "status": "initiating",
            "call_type": "pre_disbursal",
            "loan_id": request.loan_id,
            "phone_number": request.phone_number
        }
        
        call_manager = CallManager(LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET)
        background_tasks.add_task(
            call_manager.make_predisbursal_call,
            call_id,
            request.loan_id,
            request.phone_number,
            predisbursal_data
        )
        
        return CallResponse(
            success=True,
            message="Pre-disbursal verification call initiated",
            call_id=call_id,
            loan_id=request.loan_id,
            room_name=f"predisbursal-call-{call_id}",
            call_type="pre_disbursal",
            timestamp=datetime.now().isoformat()
        )
    except Exception as e:
        return CallResponse(
            success=False,
            message="Failed to initiate pre-disbursal call",
            call_type="pre_disbursal",
            timestamp=datetime.now().isoformat(),
            error=str(e)
        )


@app.get("/api/v1/call/{call_id}")
async def get_call_status(call_id: str):
    if call_id in active_calls:
        return active_calls[call_id]
    if db:
        try:
            collection = db["conversationRecords"]
            call_log = await collection.find_one({"callId": call_id})
            if call_log:
                call_log.pop('_id', None)
                return call_log
        except Exception as e:
            logger.error(f"Error: {e}")
    raise HTTPException(status_code=404, detail="Call not found")


@app.get("/api/v1/calls")
async def list_all_calls(limit: int = 50, skip: int = 0, agent_type: Optional[str] = None):
    if not db:
        raise HTTPException(status_code=503, detail="MongoDB not available")
    try:
        collection = db["conversationRecords"]
        filter_query = {}
        if agent_type == "emi_reminder":
            filter_query["agent"] = "emiReminderAgent"
        elif agent_type == "pre_disbursal":
            filter_query["agent"] = "preDisbursalAgent"
        
        total = await collection.count_documents(filter_query)
        cursor = collection.find(filter_query).sort("createdAt", -1).skip(skip).limit(limit)
        calls = await cursor.to_list(length=limit)
        
        for call in calls:
            call.pop('_id', None)
        
        return {"total": total, "limit": limit, "skip": skip, "calls": calls}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/calls/by-loan/{loan_id}")
async def get_calls_by_loan(loan_id: str, limit: int = 20):
    if not db:
        raise HTTPException(status_code=503, detail="MongoDB not available")
    try:
        collection = db["conversationRecords"]
        cursor = collection.find({"loanId": loan_id}).sort("createdAt", -1).limit(limit)
        calls = await cursor.to_list(length=limit)
        
        for call in calls:
            call.pop('_id', None)
        
        emi_calls = [c for c in calls if c.get("agent") == "emiReminderAgent"]
        predisbursal_calls = [c for c in calls if c.get("agent") == "preDisbursalAgent"]
        
        return {
            "loanId": loan_id,
            "total": len(calls),
            "emiCallsCount": len(emi_calls),
            "preDisbursalCallsCount": len(predisbursal_calls),
            "calls": calls
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/emi-reminder/calls")
async def list_emi_calls(limit: int = 50, skip: int = 0):
    if not db:
        raise HTTPException(status_code=503, detail="MongoDB not available")
    try:
        collection = db["conversationRecords"]
        filter_query = {"agent": "emiReminderAgent"}
        total = await collection.count_documents(filter_query)
        cursor = collection.find(filter_query).sort("createdAt", -1).skip(skip).limit(limit)
        calls = await cursor.to_list(length=limit)
        
        for call in calls:
            call.pop('_id', None)
        
        return {"total": total, "limit": limit, "skip": skip, "calls": calls}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/predisbursal/calls")
async def list_predisbursal_calls(limit: int = 50, skip: int = 0):
    if not db:
        raise HTTPException(status_code=503, detail="MongoDB not available")
    try:
        collection = db["conversationRecords"]
        filter_query = {"agent": "preDisbursalAgent"}
        total = await collection.count_documents(filter_query)
        cursor = collection.find(filter_query).sort("createdAt", -1).skip(skip).limit(limit)
        calls = await cursor.to_list(length=limit)
        
        for call in calls:
            call.pop('_id', None)
        
        return {"total": total, "limit": limit, "skip": skip, "calls": calls}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/api/v1/end-call/{room_name}")
async def end_call(room_name: str):
    try:
        lk_api = get_livekit_api()
        await lk_api.room.delete_room(api.DeleteRoomRequest(room=room_name))
        
        if room_name.startswith("emi-call-"):
            call_id = room_name.replace("emi-call-", "")
        elif room_name.startswith("predisbursal-call-"):
            call_id = room_name.replace("predisbursal-call-", "")
        else:
            call_id = room_name
        
        if db:
            try:
                collection = db["conversationRecords"]
                await collection.update_one(
                    {"callId": call_id},
                    {"$set": {
                        "endedAt": datetime.utcnow(),
                        "callOutcome": "manually_ended",
                        "disconnectReason": "Manually ended via API",
                        "updatedAt": datetime.utcnow()
                    }}
                )
            except Exception as e:
                logger.warning(f"Failed to update MongoDB: {e}")
        
        return {
            "success": True,
            "message": f"Call in room {room_name} has been ended",
            "timestamp": datetime.now().isoformat()
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


if __name__ == "__main__":
    uvicorn.run(
        "api_server2:app",
        host="0.0.0.0",
        port=3000,
        reload=True,
        log_level="info"
    )