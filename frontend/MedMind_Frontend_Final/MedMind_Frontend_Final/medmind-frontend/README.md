# MedMind – AI-Powered Multi-Tenant Healthcare Engagement Platform
**Helwan National University – Faculty of Intelligent System Engineering (Graduation Project Team 3)**  
*Frontend v4.0 (React 18 + Vite + Pure Modern CSS)*

---

## 🌟 Executive Overview
**MedMind** is an enterprise-grade, multi-tenant healthcare engagement and clinical documentation platform tailored for the Egyptian healthcare ecosystem. It bridges the gap between fragmented outpatient healthcare facilities, patients, physicians, and administrative teams using AI speech recognition (Whisper STT), Arabic clinical natural language processing (AraBERT NLU), automated SOAP note generation, and a teleconsultation workflow.

> **Prototype notice.** This repository is a frontend prototype. It makes no compliance or certification claim: the security-relevant behaviour here is role-scoped access, not encryption. No audio, video or other media is captured anywhere in the app. AI accuracy, latency, uptime and documentation-time figures are not measured, so none are presented as results.

---

## 🚀 Quick Start & Installation

```bash
# 1. Navigate to the project directory
cd "medmind-frontend"

# 2. Install dependencies
npm install

# 3. Run automated core integrity tests
npm test

# 4. Start the development server (runs at http://localhost:5173)
npm run dev

# 5. Production build & bundle verification
npm run build
```

---

## 🔑 Demo Access & Role Accounts
The platform features realistic authentication with password strength validation, session persistence, and instant quick-fill credentials for all 6 supported roles:

| Role | Demo Name | Email | Password | Assigned Facility / Scope |
|---|---|---|---|---|
| **Patient** | Marwan Mohamed | `marwan@demo.med` | `Password@2026` | Longitudinal EHR & Teleconsultations |
| **Doctor** | Dr. Salma Hassan | `salma@demo.med` | `Password@2026` | Al Salam Hospital (Dermatology) |
| **Receptionist** | Reception 01 (Dalia Nabil) | `rec1@demo.med` | `Password@2026` | Al Salam Hospital (Reception Desk) |
| **Provider Admin** | Karim Fouad | `padmin@demo.med` | `Password@2026` | Al Salam Hospital (Tenant TNT-0142) |
| **Laboratory Staff** | Ahmed Rashed | `lab2@demo.med` | `Password@2026` | Nile Diagnostic Labs (Dokki) |
| **Platform Admin** | System Supervisor | `admin@demo.med` | `Password@2026` | Multi-Tenant Platform Central |

---

## 🏥 Key Upgrades & Core Capabilities

### 1. Multi-Tenant Egyptian Healthcare Discovery (Part 3)
- **22 Accredited Healthcare Facilities** seeded across Cairo, Giza, and Alexandria.
- **6 Facility Types**: General Hospitals, Specialized Hospitals, Medical Clinics, Laboratories, Radiology Centers, Rehabilitation Centers.
- **6 Ownership Sectors**: Government (MOH), Private Sector, Universal Health Insurance, University Hospitals, Military Medical Services, Charity / NGO.
- **10 Core Medical Specialties**: Cardiology, Neurology, Pediatrics, Orthopedics, Dermatology, Oncology, Ophthalmology, Dentistry, Internal Medicine, Obstetrics and Gynecology.
- **Geographic Classification**: Egypt → Governorate (Cairo, Giza, Alexandria) → City / District → Facility → Branch.

### 2. Complete 13-Stage Booking Wizard (Part 5)
1. Select Egyptian Governorate
2. Select District
3. Select Healthcare Facility
4. Select Medical Specialty
5. Select Attending Doctor (Experience, Rating, Consultation Fee)
6. Select Consultation Mode (**In-Person Clinic** vs **Online Virtual Teleconsultation**)
7. Select Appointment Date
8. Select Available Slot (Automated conflict prevention)
9. Confirm Patient Information & National ID
10. Describe Symptoms & Reason for Visit
11. Review Booking Summary & Total Fee
12. Ready to Confirm Disclaimer
13. Instant Booking Confirmation & QR/Receipt Card

### 3. Bilingual AI Healthcare Chat Interface (Part 6)
- Instant toggle between **Arabic (RTL)** and **English (LTR)**.
- Voice query interface simulation with **Whisper STT** audio waveform and speech-to-text transcription.
- Medical document attachment simulation.
- Clinical NLU workflows: CBC blood panel explanation, doctor/clinic search, appointment booking intent, medication inquiry, and automatic escalation to human hospital reception.

### 4. Teleconsultation Suite (Part 7 & 8)
- Upcoming online sessions directory with countdown.
- **Virtual Waiting Room**: Camera preview placeholder (no `getUserMedia` call and no `<video>` element), microphone toggle, latency and bandwidth shown as "not measured", and **Recording Consent Management** (Accept / Decline).
- **Active Video Consultation**: participant avatars instead of a media stream, self-view PIP, mute/camera toggles, screen share toggle, in-call messaging channel, and end call button.
- **Concluded Session Summary**: Patient satisfaction rating, duration counter, and post-session AI clinical documentation pipeline progress bar.

### 5. AI Clinical Documentation & Doctor Approval (Part 9 & 10)
- Post-session automated clinical pipeline (planned feature): Audio Extraction → Whisper STT Transcription → AraBERT NLU Entity Extraction → Structured SOAP Draft. The confidence score in the demo data is illustrative.
- **Doctor AI Report Review Workbench (`/doctor/ai-reports/:id`)**:
  - Full consultation audio player and bilingual dialogue transcript with speaker diarization.
  - Interactive **SOAP Note Editor** (Subjective, Objective, Assessment, Plan).
  - Clinical decision support warnings and follow-up recommendations.
  - **Doctor Sign-Off**: Digital signature stamp, timestamp, and instant release to the patient's EHR.
  - Reject workflow with mandatory clinical rationale.

### 6. Longitudinal Electronic Health Record (EHR) (Part 11)
- Header: the signed-in patient's own record (demo patient `P-1002`), National ID, insurance provider, Private Record badge.
- Summary metric cards: Active Conditions, Documented Allergies, Listed Medications, Available Reports.
- Medical history timeline with date stamps.
- Strict isolation: AI drafts are restricted to the attending physician; only officially signed reports appear in the patient EHR.

### 7. Operational Analytics & Intelligence (Part 12)
- **Platform Analytics**: Facility, doctor, appointment and report counts, governorate distribution bars, and ownership categories. Every figure is a count from the demo data; no latency, uptime or accuracy metric is claimed.
- **Provider Analytics**: Modality breakdown (In-person vs Teleconsultation), branch performance, patient waiting times.
- **Doctor Analytics**: Encounter volume, AI SOAP drafts and approvals. Charting-time savings have not been measured and are not claimed.

---

## 📡 API Service Adapters & Backend Contracts
MedMind provides a typed service layer (`src/services/`) designed for seamless integration with FastAPI backend services when `VITE_USE_MOCK=false`:

- `authService.js`: `POST /api/v1/auth/token`, `POST /api/v1/auth/register`
- `providerService.js`: `GET /api/v1/providers`, `GET /api/v1/doctors`, `GET /api/v1/slots`
- `appointmentService.js`: `POST /api/v1/appointments`, `PUT /api/v1/appointments/:id`
- `teleconsultService.js`: `POST /api/v1/teleconsult/rooms/:id/join`, `POST /api/v1/teleconsult/rooms/:id/consent`
- `aiDocumentationService.js`: `POST /api/v1/ai/pipeline/transcribe`, `PUT /api/v1/ai/reports/:id/soap`, `POST /api/v1/ai/reports/:id/approve`
