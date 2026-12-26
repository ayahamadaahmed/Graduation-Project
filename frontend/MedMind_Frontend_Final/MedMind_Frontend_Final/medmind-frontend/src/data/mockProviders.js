// MedMind Healthcare Facilities & Provider Directory
// Multi-tenant architecture covering Egyptian geographic classification, ownership categories, and facility types.

import { todayISO, rangeISO } from '../utils/dates.js'

export const FACILITY_TYPES = [
  { id: 'general_hospital', label: 'General Hospital', labelAr: 'مستشفى عام', icon: 'Hospital' },
  { id: 'specialized_hospital', label: 'Specialized Hospital', labelAr: 'مستشفى تخصصي', icon: 'Sparkles' },
  { id: 'clinic', label: 'Medical Clinic / Polyclinic', labelAr: 'عيادة / مجمع عيادات', icon: 'Stethoscope' },
  { id: 'lab', label: 'Medical Laboratory', labelAr: 'معمل تحاليل طبية', icon: 'FlaskConical' },
  { id: 'radiology', label: 'Radiology & Imaging Center', labelAr: 'مركز أشعة وتصوير طبي', icon: 'ScanLine' },
  { id: 'rehab', label: 'Rehabilitation & Physical Therapy', labelAr: 'مركز تأهيل وعلاج طبيعي', icon: 'HeartHandshake' }
]

export const OWNERSHIP_CATEGORIES = [
  { id: 'government', label: 'Government (MOH)', labelAr: 'حكومي (وزارة الصحة)' },
  { id: 'private', label: 'Private Sector', labelAr: 'قطاع خاص' },
  { id: 'insurance', label: 'Universal Health Insurance', labelAr: 'تأمين صحي شامل' },
  { id: 'university', label: 'University Hospital', labelAr: 'مستشفى جامعي' },
  { id: 'military', label: 'Military Medical Services', labelAr: 'خدمات طبية عسكرية' },
  { id: 'charity', label: 'Charity / NGO', labelAr: 'أهلي / مؤسسة خيرية' }
]

export const SPECIALTIES = [
  { id: 'Cardiology', label: 'Cardiology', labelAr: 'أمراض القلب والأوعية الدموية' },
  { id: 'Neurology', label: 'Neurology', labelAr: 'مخ وأعصاب' },
  { id: 'Pediatrics', label: 'Pediatrics', labelAr: 'طب الأطفال' },
  { id: 'Orthopedics', label: 'Orthopedics', labelAr: 'جراحة العظام والمفاصل' },
  { id: 'Dermatology', label: 'Dermatology', labelAr: 'الأمراض الجلدية والتناسلية' },
  { id: 'Oncology', label: 'Oncology', labelAr: 'علاج الأورام' },
  { id: 'Ophthalmology', label: 'Ophthalmology', labelAr: 'طب وجراحة العيون' },
  { id: 'Dentistry', label: 'Dentistry', labelAr: 'طب وجراحة الأسنان' },
  { id: 'Internal Medicine', label: 'Internal Medicine', labelAr: 'الأمراض الباطنة العامة' },
  { id: 'Obstetrics and Gynecology', label: 'Obstetrics & Gynecology', labelAr: 'نساء وتوليد' }
]

export const GOVERNORATES = [
  {
    id: 'cairo',
    name: 'Cairo',
    nameAr: 'القاهرة',
    districts: ['Downtown', 'Nasr City', 'Heliopolis', 'Maadi', 'New Cairo', 'Zamalek', 'Shoubra', 'Helwan']
  },
  {
    id: 'giza',
    name: 'Giza',
    nameAr: 'الجيزة',
    districts: ['Dokki', 'Mohandessin', '6th of October', 'Sheikh Zayed', 'Haram', 'Faisal']
  },
  {
    id: 'alexandria',
    name: 'Alexandria',
    nameAr: 'الإسكندرية',
    districts: ['Smouha', 'Sporting', 'Sidi Gaber', 'Miami', 'Montaza', 'Downtown Alex']
  }
]

// Legacy category alias helper for backward compatibility
export const CATEGORIES = FACILITY_TYPES
export const catLabel = id => {
  const f = FACILITY_TYPES.find(c => c.id === id)
  if (f) return f.label
  const o = OWNERSHIP_CATEGORIES.find(c => c.id === id)
  if (o) return o.label
  return id
}

// 22 comprehensive healthcare facilities across Cairo, Giza, and Alexandria
export const providers = [
  {
    id: 'pr1',
    category: 'general_hospital',
    ownership: 'private',
    tenantId: 'TNT-0142',
    name: 'Al Salam International Hospital',
    nameAr: 'مستشفى السلام الدولي',
    governorate: 'Cairo',
    district: 'Maadi',
    location: 'Corniche El Nile, Maadi, Cairo',
    availableToday: true,
    next: 'Today 4:30 PM',
    visits: ['In-person', 'Online'],
    hours: '24/7 Emergency & Clinics 08:00 - 22:00',
    phone: '+20 2 19885',
    rating: 4.8,
    branches: [
      { id: 'b1', name: 'Maadi Main Branch' },
      { id: 'b2', name: 'New Cairo Medical Center' }
    ],
    specialties: ['Cardiology', 'Dermatology', 'Orthopedics', 'Internal Medicine', 'Neurology'],
    services: ['Emergency Care', 'Specialized Consultations', 'Teleconsultation', 'Cardiac ICU', 'Laboratory', 'Radiology'],
    status: 'Active'
  },
  {
    id: 'pr2',
    category: 'clinic',
    ownership: 'private',
    tenantId: 'TNT-0171',
    name: 'CityCare PolyClinic',
    nameAr: 'مجمع سيتي كير الطبي',
    governorate: 'Giza',
    district: 'Dokki',
    location: '14 Mossadak St, Dokki, Giza',
    availableToday: true,
    next: 'Today 6:00 PM',
    visits: ['In-person', 'Online'],
    hours: 'Sat-Thu 09:00 - 22:00',
    phone: '+20 2 3761 4000',
    rating: 4.6,
    branches: [
      { id: 'b3', name: 'Dokki Main Clinic' }
    ],
    specialties: ['Internal Medicine', 'Pediatrics', 'Dentistry', 'Dermatology'],
    services: ['Outpatient Consultation', 'Pediatric Care', 'Vaccinations', 'Dental Implants', 'Teleconsultation'],
    status: 'Active'
  },
  {
    id: 'pr3',
    category: 'specialized_hospital',
    ownership: 'private',
    tenantId: 'TNT-0188',
    name: 'Dar Al Fouad Hospital',
    nameAr: 'مستشفى دار الفؤاد',
    governorate: 'Giza',
    district: '6th of October',
    location: '26th of July Corridor, 6th of October, Giza',
    availableToday: true,
    next: 'Today 5:00 PM',
    visits: ['In-person', 'Online'],
    hours: '24/7 Operation',
    phone: '+20 2 16370',
    rating: 4.9,
    branches: [
      { id: 'b4', name: '6th of October Campus' },
      { id: 'b5', name: 'Nasr City Specialized Branch' }
    ],
    specialties: ['Cardiology', 'Oncology', 'Orthopedics', 'Neurology', 'Internal Medicine'],
    services: ['Open Heart Surgery', 'Oncology Center', 'Advanced Diagnostic Imaging', 'Telehealth Clinic'],
    status: 'Active'
  },
  {
    id: 'pr4',
    category: 'lab',
    ownership: 'private',
    tenantId: 'TNT-0203',
    name: 'Nile Diagnostic Labs',
    nameAr: 'معامل النيل التشخيصية',
    governorate: 'Giza',
    district: 'Dokki',
    location: '42 Tahrir St, Dokki, Giza',
    availableToday: true,
    next: 'Walk-in Today (No wait)',
    visits: ['In-person'],
    hours: 'Daily 07:00 - 23:00',
    phone: '+20 2 3338 1200',
    rating: 4.7,
    branches: [
      { id: 'b6', name: 'Dokki Central Lab' },
      { id: 'b7', name: 'Mohandessin Branch' }
    ],
    specialties: ['Internal Medicine', 'Oncology'],
    services: ['CBC & Hematology', 'Biochemistry & Renal Panels', 'Hormonal Profiles', 'PCR & Molecular Biology', 'Home Sampling'],
    status: 'Active'
  },
  {
    id: 'pr5',
    category: 'radiology',
    ownership: 'private',
    tenantId: 'TNT-0230',
    name: 'Cairo Scan Radiology & Imaging',
    nameAr: 'كايرو سكان للأشعة والتحاليل',
    governorate: 'Cairo',
    district: 'Heliopolis',
    location: '18 Baghdad St, Korba, Heliopolis, Cairo',
    availableToday: true,
    next: 'Today 7:00 PM',
    visits: ['In-person'],
    hours: 'Daily 08:00 - 00:00',
    phone: '+20 2 19144',
    rating: 4.8,
    branches: [
      { id: 'b8', name: 'Heliopolis Korba Branch' },
      { id: 'b9', name: 'Maadi Degla Branch' }
    ],
    specialties: ['Neurology', 'Orthopedics', 'Oncology', 'Cardiology'],
    services: ['MRI (3 Tesla)', 'Multi-slice CT Scan', 'Ultrasound & 4D Doppler', 'Digital Mammography', 'DEXA Bone Density'],
    status: 'Active'
  },
  {
    id: 'pr6',
    category: 'specialized_hospital',
    ownership: 'university',
    tenantId: 'TNT-0245',
    name: 'Ain Shams University Specialized Hospital',
    nameAr: 'مستشفى عين شمس التخصصي',
    governorate: 'Cairo',
    district: 'Nasr City',
    location: 'El Khalifa El Maamoun St, Abbassia / Nasr City, Cairo',
    availableToday: false,
    next: 'Tomorrow 10:00 AM',
    visits: ['In-person', 'Online'],
    hours: '24/7 Emergency & Clinics 09:00 - 21:00',
    phone: '+20 2 2482 1000',
    rating: 4.5,
    branches: [
      { id: 'b10', name: 'Abbassia Main Campus' }
    ],
    specialties: ['Cardiology', 'Pediatrics', 'Neurology', 'Obstetrics and Gynecology', 'Oncology'],
    services: ['Academic Consultations', 'Advanced Surgeries', 'Organ Transplantation', 'Pediatric Intensive Care'],
    status: 'Active'
  },
  {
    id: 'pr7',
    category: 'charity',
    ownership: 'charity',
    tenantId: 'TNT-0260',
    name: 'Magdi Yacoub Heart Foundation',
    nameAr: 'مؤسسة مجدي يعقوب لأمراض وأبحاث القلب',
    governorate: 'Giza',
    district: '6th of October',
    location: 'Zewail City of Science & Technology, 6th of October, Giza',
    availableToday: false,
    next: 'Tomorrow 09:00 AM',
    visits: ['In-person', 'Online'],
    hours: 'Sat-Thu 08:30 - 18:00',
    phone: '+20 2 19731',
    rating: 5.0,
    branches: [
      { id: 'b11', name: '6th of October Cardiac Center' }
    ],
    specialties: ['Cardiology', 'Pediatrics'],
    services: ['Pediatric Cardiology', 'Electrophysiology', 'Cardiac Catheterization', 'Cardiothoracic Surgery', 'Charity Care'],
    status: 'Active'
  },
  {
    id: 'pr8',
    category: 'charity',
    ownership: 'charity',
    tenantId: 'TNT-0275',
    name: 'Baheya Breast Cancer Foundation',
    nameAr: 'مؤسسة بهية للاكتشاف المبكر وعلاج سرطان الثدي',
    governorate: 'Giza',
    district: 'Haram',
    location: '4 Allam St, El Haram, Giza',
    availableToday: true,
    next: 'Today 11:30 AM',
    visits: ['In-person', 'Online'],
    hours: 'Sat-Thu 08:00 - 17:00',
    phone: '+20 2 16602',
    rating: 4.9,
    branches: [
      { id: 'b12', name: 'Haram Center' },
      { id: 'b13', name: 'Sheikh Zayed Hospital' }
    ],
    specialties: ['Oncology', 'Radiology', 'Obstetrics and Gynecology'],
    services: ['Early Detection Mammogram', 'Chemotherapy Suite', 'Oncology Surgery', 'Psychological Support', 'Genetic Counseling'],
    status: 'Active'
  },
  {
    id: 'pr9',
    category: 'general_hospital',
    ownership: 'university',
    tenantId: 'TNT-0290',
    name: 'Kasr Al-Aini University Hospital',
    nameAr: 'مستشفيات جامعة القاهرة (قصر العيني)',
    governorate: 'Cairo',
    district: 'Downtown',
    location: 'Kasr Al-Aini St, El Manial, Cairo',
    availableToday: true,
    next: 'Today 12:00 PM',
    visits: ['In-person'],
    hours: '24/7 Public & Specialized Care',
    phone: '+20 2 2365 4444',
    rating: 4.3,
    branches: [
      { id: 'b14', name: 'Old Kasr Al-Aini' },
      { id: 'b15', name: 'New French Teaching Hospital' }
    ],
    specialties: ['Internal Medicine', 'Cardiology', 'Neurology', 'Orthopedics', 'Dermatology', 'Ophthalmology'],
    services: ['Tertiary Medical Care', 'Trauma Center', 'Renal Dialysis', 'Comprehensive Outpatient Clinics'],
    status: 'Active'
  },
  {
    id: 'pr10',
    category: 'general_hospital',
    ownership: 'military',
    tenantId: 'TNT-0310',
    name: 'Armed Forces Medical Complex (Maadi)',
    nameAr: 'المجمع الطبي للقوات المسلحة بالمعادي',
    governorate: 'Cairo',
    district: 'Maadi',
    location: 'Corniche El Maadi, Cairo',
    availableToday: false,
    next: 'Tomorrow 11:00 AM',
    visits: ['In-person', 'Online'],
    hours: '24/7 Military & Civilian Healthcare',
    phone: '+20 2 2525 6111',
    rating: 4.8,
    branches: [
      { id: 'b16', name: 'Maadi Medical Complex' }
    ],
    specialties: ['Cardiology', 'Orthopedics', 'Neurology', 'Ophthalmology', 'Internal Medicine'],
    services: ['Military Hospital Care', 'Advanced Orthopedic Surgery', 'Neuro-trauma Unit', 'VIP Suites'],
    status: 'Active'
  },
  {
    id: 'pr11',
    category: 'specialized_hospital',
    ownership: 'military',
    tenantId: 'TNT-0325',
    name: 'Air Force Specialized Hospital',
    nameAr: 'مستشفى القوات الجوية التخصصي',
    governorate: 'Cairo',
    district: 'New Cairo',
    location: '90th North St, 5th Settlement, New Cairo',
    availableToday: true,
    next: 'Today 3:00 PM',
    visits: ['In-person', 'Online'],
    hours: '24/7 Emergency & Clinics',
    phone: '+20 2 19448',
    rating: 4.7,
    branches: [
      { id: 'b17', name: '5th Settlement Main Hospital' }
    ],
    specialties: ['Pediatrics', 'Cardiology', 'Dermatology', 'Dentistry', 'Obstetrics and Gynecology'],
    services: ['Robotic Surgery', 'Pediatric ICU', 'Cosmetic Dermatology', 'Comprehensive Dental Center'],
    status: 'Active'
  },
  {
    id: 'pr12',
    category: 'general_hospital',
    ownership: 'insurance',
    tenantId: 'TNT-0340',
    name: 'Nasr City Health Insurance Hospital',
    nameAr: 'مستشفى التأمين الصحي بمدينة نصر',
    governorate: 'Cairo',
    district: 'Nasr City',
    location: 'Tayaran St, Nasr City, Cairo',
    availableToday: true,
    next: 'Today 1:00 PM',
    visits: ['In-person'],
    hours: '24/7 Insurance Patients & Walk-ins',
    phone: '+20 2 2261 7000',
    rating: 4.2,
    branches: [
      { id: 'b18', name: 'Nasr City Central Hospital' }
    ],
    specialties: ['Internal Medicine', 'Pediatrics', 'Orthopedics', 'Ophthalmology'],
    services: ['Universal Health Insurance Coverage', 'Chronic Medication Dispensing', 'Outpatient Consultations'],
    status: 'Active'
  },
  {
    id: 'pr13',
    category: 'rehab',
    ownership: 'private',
    tenantId: 'TNT-0355',
    name: 'Nile Ortho & Sports Rehabilitation Center',
    nameAr: 'مركز النيل لجراحة العظام وتأهيل الرياضيين',
    governorate: 'Cairo',
    district: 'Zamalek',
    location: '22 Gezira St, Zamalek, Cairo',
    availableToday: true,
    next: 'Today 5:30 PM',
    visits: ['In-person', 'Online'],
    hours: 'Daily 10:00 - 21:00',
    phone: '+20 2 2736 8800',
    rating: 4.9,
    branches: [
      { id: 'b19', name: 'Zamalek Sports Center' },
      { id: 'b20', name: 'Sheikh Zayed Branch' }
    ],
    specialties: ['Orthopedics'],
    services: ['Sports Injury Rehab', 'Post-Op Knee/Spine Rehabilitation', 'Hydrotherapy', 'Virtual Posture Assessment'],
    status: 'Active'
  },
  {
    id: 'pr14',
    category: 'clinic',
    ownership: 'private',
    tenantId: 'TNT-0370',
    name: 'NeuroPedia Child Neurology & Developmental Clinic',
    nameAr: 'عيادات نيوروبيديا لمخ وأعصاب وتطور الطفل',
    governorate: 'Giza',
    district: 'Mohandessin',
    location: '15 Batal Ahmed Abdel Aziz, Mohandessin, Giza',
    availableToday: false,
    next: 'Tomorrow 4:00 PM',
    visits: ['In-person', 'Online'],
    hours: 'Sat-Thu 12:00 - 20:00',
    phone: '+20 2 3749 5500',
    rating: 4.9,
    branches: [
      { id: 'b21', name: 'Mohandessin Pediatric Clinic' }
    ],
    specialties: ['Neurology', 'Pediatrics'],
    services: ['EEG Brain Mapping', 'Autism & ADHD Evaluation', 'Pediatric Speech Therapy', 'Online Neurological Consult'],
    status: 'Active'
  },
  {
    id: 'pr15',
    category: 'general_hospital',
    ownership: 'university',
    tenantId: 'TNT-0385',
    name: 'Alexandria University Main Hospital',
    nameAr: 'المستشفى الرئيسي الجامعي بالإسكندرية (الميري)',
    governorate: 'Alexandria',
    district: 'Sidi Gaber',
    location: 'Champollion St, Azarita / Sidi Gaber, Alexandria',
    availableToday: true,
    next: 'Today 2:30 PM',
    visits: ['In-person'],
    hours: '24/7 Academic & Emergency Services',
    phone: '+20 3 486 2000',
    rating: 4.4,
    branches: [
      { id: 'b22', name: 'Azarita Campus' }
    ],
    specialties: ['Internal Medicine', 'Cardiology', 'Orthopedics', 'Ophthalmology', 'Obstetrics and Gynecology'],
    services: ['Emergency Surgery', 'Tertiary Referrals', 'Specialized Eye Clinic', 'Obstetric Ward'],
    status: 'Active'
  },
  {
    id: 'pr16',
    category: 'general_hospital',
    ownership: 'private',
    tenantId: 'TNT-0400',
    name: 'Mabaret El Asafra Hospital',
    nameAr: 'مستشفيات مبرة العصافرة التخصصية',
    governorate: 'Alexandria',
    district: 'Smouha',
    location: '14 Victor Emmanuel St, Smouha, Alexandria',
    availableToday: true,
    next: 'Today 6:30 PM',
    visits: ['In-person', 'Online'],
    hours: '24/7 Comprehensive Healthcare',
    phone: '+20 3 427 0000',
    rating: 4.7,
    branches: [
      { id: 'b23', name: 'Smouha Branch' },
      { id: 'b24', name: 'Asafra East Branch' }
    ],
    specialties: ['Cardiology', 'Pediatrics', 'Dermatology', 'Orthopedics', 'Dentistry'],
    services: ['Private Inpatient Suites', 'Neonatal ICU', 'Laser Dermatology', 'Virtual Consultations'],
    status: 'Active'
  },
  {
    id: 'pr17',
    category: 'specialized_hospital',
    ownership: 'government',
    tenantId: 'TNT-0415',
    name: 'El Galaa Teaching Hospital for Women & Children',
    nameAr: 'مستشفى الجلاء التعليمي للولادة والأطفال',
    governorate: 'Cairo',
    district: 'Downtown',
    location: 'El Galaa St, Boulaq / Downtown, Cairo',
    availableToday: true,
    next: 'Today 10:30 AM',
    visits: ['In-person'],
    hours: '24/7 Maternity & Neonatal Services',
    phone: '+20 2 2575 1900',
    rating: 4.3,
    branches: [
      { id: 'b25', name: 'Downtown Maternity Campus' }
    ],
    specialties: ['Obstetrics and Gynecology', 'Pediatrics'],
    services: ['Natural & C-Section Delivery', 'High-Risk Pregnancy Unit', 'Premature Baby Incubators', 'Fetal Medicine'],
    status: 'Active'
  },
  {
    id: 'pr18',
    category: 'clinic',
    ownership: 'private',
    tenantId: 'TNT-0430',
    name: 'El Merghany Specialized Dental Center',
    nameAr: 'مركز الميرغني التخصصي لطب الأسنان',
    governorate: 'Cairo',
    district: 'Heliopolis',
    location: '88 El Merghany St, Heliopolis, Cairo',
    availableToday: true,
    next: 'Today 8:00 PM',
    visits: ['In-person'],
    hours: 'Sat-Thu 10:00 - 22:00',
    phone: '+20 2 2418 3330',
    rating: 4.8,
    branches: [
      { id: 'b26', name: 'Heliopolis Dental Center' }
    ],
    specialties: ['Dentistry'],
    services: ['Cosmetic Dentistry & Veneers', 'Orthodontics & Aligners', 'Microscopic Root Canal', 'Pediatric Dentistry'],
    status: 'Active'
  },
  {
    id: 'pr19',
    category: 'lab',
    ownership: 'private',
    tenantId: 'TNT-0445',
    name: 'Al Borg Medical Laboratories',
    nameAr: 'معامل البرج للتحاليل الطبية',
    governorate: 'Alexandria',
    district: 'Miami',
    location: 'Gamal Abdel Nasser St, Miami, Alexandria',
    availableToday: true,
    next: 'Walk-in Today',
    visits: ['In-person'],
    hours: 'Daily 08:00 - 23:00',
    phone: '+20 3 19911',
    rating: 4.7,
    branches: [
      { id: 'b27', name: 'Miami Branch' },
      { id: 'b28', name: 'Sporting Branch' }
    ],
    specialties: ['Internal Medicine', 'Oncology'],
    services: ['Complete Clinical Chemistry', 'Allergy Profiles', 'Thyroid Function Panels', 'Fast Electronic Results'],
    status: 'Active'
  },
  {
    id: 'pr20',
    category: 'rehab',
    ownership: 'private',
    tenantId: 'TNT-0460',
    name: 'PhysioCare Rehabilitation & Spine Center',
    nameAr: 'مركز فيزيو كير للعلاج الطبيعي وتأهيل العمود الفقري',
    governorate: 'Cairo',
    district: 'New Cairo',
    location: 'South 90th St, Medical Park Premier, New Cairo',
    availableToday: false,
    next: 'Tomorrow 2:00 PM',
    visits: ['In-person', 'Online'],
    hours: 'Daily 09:00 - 21:00',
    phone: '+20 2 2810 5000',
    rating: 4.8,
    branches: [
      { id: 'b29', name: 'Medical Park New Cairo' }
    ],
    specialties: ['Orthopedics', 'Neurology'],
    services: ['Non-Surgical Spine Decompression', 'Acupuncture & Dry Needling', 'Stroke Motor Recovery', 'Tele-Physiotherapy'],
    status: 'Active'
  },
  {
    id: 'pr21',
    category: 'specialized_hospital',
    ownership: 'university',
    tenantId: 'TNT-0475',
    name: 'National Cancer Institute (Cairo University)',
    nameAr: 'المعهد القومي للأورام - جامعة القاهرة',
    governorate: 'Cairo',
    district: 'Downtown',
    location: 'Fom El Khalig, Kasr Al-Aini St, Cairo',
    availableToday: true,
    next: 'Today 11:00 AM',
    visits: ['In-person', 'Online'],
    hours: '24/7 Oncology Specialized Institute',
    phone: '+20 2 2368 2000',
    rating: 4.6,
    branches: [
      { id: 'b30', name: 'Fom El Khalig Main Institute' },
      { id: 'b31', name: '500 500 Sheikh Zayed Campus' }
    ],
    specialties: ['Oncology', 'Radiology', 'Internal Medicine'],
    services: ['Radiation Therapy', 'Surgical Oncology', 'Immunotherapy & Clinical Trials', 'Tumor Board Review'],
    status: 'Active'
  },
  {
    id: 'pr22',
    category: 'clinic',
    ownership: 'private',
    tenantId: 'TNT-0490',
    name: 'Alex Eye & Vision Care Clinic',
    nameAr: 'مركز الإسكندرية للعيون والرؤية',
    governorate: 'Alexandria',
    district: 'Sporting',
    location: 'Port Said St, Sporting, Alexandria',
    availableToday: true,
    next: 'Today 4:00 PM',
    visits: ['In-person', 'Online'],
    hours: 'Sat-Thu 11:00 - 21:00',
    phone: '+20 3 543 9000',
    rating: 4.9,
    branches: [
      { id: 'b32', name: 'Sporting Eye Clinic' }
    ],
    specialties: ['Ophthalmology'],
    services: ['Femto-LASIK & Vision Correction', 'Cataract Phacoemulsification', 'Diabetic Retinopathy Management', 'Pediatric Eye Care'],
    status: 'Active'
  }
]

// 16 Experienced Medical Doctors across specialties
export const doctors = [
  {
    id: 'd1',
    name: 'Dr. Salma Hassan',
    nameAr: 'د. سلمى حسن',
    title: 'Consultant Dermatologist',
    specialty: 'Dermatology',
    providerId: 'pr1',
    branch: 'Maadi Main Branch',
    exp: 14,
    rating: 4.9,
    fee: 450,
    onlineFee: 350,
    languages: ['Arabic', 'English'],
    about: 'Consultant of Dermatology, Laser and Aesthetic Medicine. Former fellow at King’s College London.'
  },
  {
    id: 'd2',
    name: 'Dr. Omar Ali',
    nameAr: 'د. عمر علي',
    title: 'Specialist Internal Medicine',
    specialty: 'Internal Medicine',
    providerId: 'pr2',
    branch: 'Dokki Main Clinic',
    exp: 9,
    rating: 4.7,
    fee: 300,
    onlineFee: 250,
    languages: ['Arabic', 'English'],
    about: 'Specialist in chronic disease management, diabetes mellitus, and adult gastroenterology.'
  },
  {
    id: 'd3',
    name: 'Dr. Ahmed Khaled',
    nameAr: 'د. أحمد خالد',
    title: 'Professor of Cardiology',
    specialty: 'Cardiology',
    providerId: 'pr1',
    branch: 'Maadi Main Branch',
    exp: 18,
    rating: 5.0,
    fee: 600,
    onlineFee: 500,
    languages: ['Arabic', 'English', 'French'],
    about: 'Professor of Interventional Cardiology, Cairo University. Member of the European Society of Cardiology.'
  },
  {
    id: 'd4',
    name: 'Dr. Sara Mohamed',
    nameAr: 'د. سارة محمد',
    title: 'Consultant Medical Oncology',
    specialty: 'Oncology',
    providerId: 'pr8',
    branch: 'Haram Center',
    exp: 11,
    rating: 4.8,
    fee: 500,
    onlineFee: 400,
    languages: ['Arabic', 'English'],
    about: 'Consultant Medical Oncology and Breast Cancer Specialist. Leads multidisciplinary tumor board.'
  },
  {
    id: 'd5',
    name: 'Dr. Hana Fouad',
    nameAr: 'د. هنا فؤاد',
    title: 'Consultant Diagnostic Radiology',
    specialty: 'Radiology',
    providerId: 'pr5',
    branch: 'Heliopolis Korba Branch',
    exp: 12,
    rating: 4.9,
    fee: 400,
    onlineFee: 300,
    languages: ['Arabic', 'English'],
    about: 'Specialist in Neuro-imaging and musculoskeletal MRI diagnostics.'
  },
  {
    id: 'd6',
    name: 'Dr. Layla Mostafa',
    nameAr: 'د. ليلى مصطفى',
    title: 'Specialist Dermatologist',
    specialty: 'Dermatology',
    providerId: 'pr11',
    branch: '5th Settlement Main Hospital',
    exp: 8,
    rating: 4.7,
    fee: 350,
    onlineFee: 300,
    languages: ['Arabic', 'English'],
    about: 'Dermatology and phototherapy specialist, focusing on psoriasis and eczema.'
  },
  {
    id: 'd7',
    name: 'Dr. Youssef El-Sayed',
    nameAr: 'د. يوسف السيد',
    title: 'Consultant Pediatrician',
    specialty: 'Pediatrics',
    providerId: 'pr6',
    branch: 'Abbassia Main Campus',
    exp: 16,
    rating: 4.9,
    fee: 400,
    onlineFee: 350,
    languages: ['Arabic', 'English'],
    about: 'Consultant Pediatric Pulmonologist and Neonatologist, Ain Shams University.'
  },
  {
    id: 'd8',
    name: 'Dr. Nourhan Tarek',
    nameAr: 'د. نورهان طارق',
    title: 'Consultant Pediatric Neurologist',
    specialty: 'Neurology',
    providerId: 'pr14',
    branch: 'Mohandessin Pediatric Clinic',
    exp: 13,
    rating: 5.0,
    fee: 550,
    onlineFee: 450,
    languages: ['Arabic', 'English'],
    about: 'Specialized in child epilepsy, developmental delay, and pediatric EEG diagnostics.'
  },
  {
    id: 'd9',
    name: 'Dr. Karim Abdel-Rahman',
    nameAr: 'د. كريم عبد الرحمن',
    title: 'Consultant Orthopedic Surgeon',
    specialty: 'Orthopedics',
    providerId: 'pr13',
    branch: 'Zamalek Sports Center',
    exp: 15,
    rating: 4.9,
    fee: 550,
    onlineFee: 450,
    languages: ['Arabic', 'English'],
    about: 'Knee arthroscopy, ACL reconstruction, and sports medicine consultant.'
  },
  {
    id: 'd10',
    name: 'Dr. Mostafa Mahmoud',
    nameAr: 'د. مصطفى محمود',
    title: 'Consultant Ophthalmologist',
    specialty: 'Ophthalmology',
    providerId: 'pr22',
    branch: 'Sporting Eye Clinic',
    exp: 20,
    rating: 4.9,
    fee: 450,
    onlineFee: 350,
    languages: ['Arabic', 'English'],
    about: 'Refractive surgery (LASIK, PRK) and cataract consultant with over 5000 procedures.'
  },
  {
    id: 'd11',
    name: 'Dr. Mona El-Shazly',
    nameAr: 'د. منى الشاذلي',
    title: 'Consultant Obstetrics & Gynecology',
    specialty: 'Obstetrics and Gynecology',
    providerId: 'pr17',
    branch: 'Downtown Maternity Campus',
    exp: 17,
    rating: 4.8,
    fee: 400,
    onlineFee: 300,
    languages: ['Arabic', 'English'],
    about: 'High-risk obstetrics, 4D anomaly ultrasound, and minimally invasive gynecologic surgery.'
  },
  {
    id: 'd12',
    name: 'Dr. Tamer Zaki',
    nameAr: 'د. تامر زكي',
    title: 'Consultant Oral & Dental Surgeon',
    specialty: 'Dentistry',
    providerId: 'pr18',
    branch: 'Heliopolis Dental Center',
    exp: 14,
    rating: 4.8,
    fee: 350,
    onlineFee: 250,
    languages: ['Arabic', 'English'],
    about: 'Digital smile design, immediate dental implants, and laser gum therapy.'
  },
  {
    id: 'd13',
    name: 'Dr. Sherif Mansour',
    nameAr: 'د. شريف منصور',
    title: 'Consultant Cardiothoracic Surgery',
    specialty: 'Cardiology',
    providerId: 'pr7',
    branch: '6th of October Cardiac Center',
    exp: 19,
    rating: 5.0,
    fee: 650,
    onlineFee: 500,
    languages: ['Arabic', 'English'],
    about: 'Adult and congenital cardiac surgery specialist, Magdi Yacoub Heart Foundation.'
  },
  {
    id: 'd14',
    name: 'Dr. Hazem Rady',
    nameAr: 'د. حازم راضي',
    title: 'Physical Medicine & Spine Rehab Consultant',
    specialty: 'Orthopedics',
    providerId: 'pr20',
    branch: 'Medical Park New Cairo',
    exp: 12,
    rating: 4.7,
    fee: 400,
    onlineFee: 300,
    languages: ['Arabic', 'English'],
    about: 'Spine rehabilitation, posture correction, and neurological gait retraining.'
  },
  {
    id: 'd15',
    name: 'Dr. Hend Hosny',
    nameAr: 'د. هند حسني',
    title: 'Consultant Clinical Hematology & Oncology',
    specialty: 'Oncology',
    providerId: 'pr21',
    branch: 'Fom El Khalig Main Institute',
    exp: 15,
    rating: 4.9,
    fee: 500,
    onlineFee: 400,
    languages: ['Arabic', 'English'],
    about: 'Clinical hematologist and bone marrow transplantation consultant.'
  },
  {
    id: 'd16',
    name: 'Dr. Bassem Fathy',
    nameAr: 'د. باسم فتحي',
    title: 'Consultant Cardiologist & Heart Failure Specialist',
    specialty: 'Cardiology',
    providerId: 'pr3',
    branch: '6th of October Campus',
    exp: 16,
    rating: 4.9,
    fee: 600,
    onlineFee: 500,
    languages: ['Arabic', 'English'],
    about: 'Non-invasive cardiac imaging, transesophageal echocardiography, and heart failure specialist.'
  }
]

// Booking dates: the next 14 calendar days starting from the real current date (never a frozen one).
export const dates = rangeISO(todayISO(), 14)

export const byId = (list, id) => list.find(x => x.id === id)
