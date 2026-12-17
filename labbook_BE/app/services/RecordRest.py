# -*- coding:utf-8 -*-
import logging
from datetime import datetime
from decimal import Decimal

from flask import request
from flask_restful import Resource

from app.models.Analysis import Analysis
from app.models.Audit import Audit
from app.models.Constants import Constants
from app.models.Doctor import Doctor
from app.models.External import External
from app.models.File import File
from app.models.General import compose_ret
from app.models.Logs import Logs
from app.models.Patient import Patient
from app.models.Product import Product
from app.models.Record import Record
from app.models.Result import Result
from app.models.User import User
from app.models.Various import Various
from app.security.oauth_routes import require_oauth

# Names exported when this module is imported with "*" (see app/__init__.py).
# Without __all__, "import *" also brings in this module's own imports
# (Constants, datetime, logging...) and they leak into the caller.
__all__ = [
    'RecordList',
    'RecordListFromExt',
    'RecordDet',
    'RecordDetFromExt',
    'RecordComm',
    'RecordLast',
    'RecordNext',
    'RecordStat',
    'RecordListAna',
    'RecordNbEmer',
    'RecordNbRecTech',
    'RecordNbRecBio',
    'RecordNbRec',
    'RecordNbRecToday',
    'RecordValid',
    'RecordNumInt',
    'RecordListUpdatedFromExt',
    'RecordAnaRefFromExt',
    'RecordAnaCancelFromExt',
]

# Record status as the letters already used by RecordListFromExt
cst_status_letter = {181: 'N', 182: 'A', 253: 'IA', 254: 'T', 255: 'IT', 256: 'B'}


def analysis_for_exchange(analysis):
    """
    Build one requested analysis for a third-party application.
    """
    return {
        "ana_id":    analysis['id_req'],
        "ana_code":  analysis['ana_code'],
        "ana_name":  analysis['ana_name'],
        "ana_loinc": analysis['ana_loinc'],
        "ana_emer":  'Y' if analysis['urgent'] == 4 else 'N',
        "ana_out":   'Y' if analysis['outsourced'] == 4 else 'N'
    }


def record_for_exchange(record):
    """
    Build one record for a third-party application, analyses left out. Shared by the read of
    a single record and by the list of the changed ones.
    """
    return {
        "rec_id":           record['id_data'],
        "rec_num":          record['num_dos_an'],
        "rec_num_int":      record['rec_num_int'] if record['rec_num_int'] else '',
        "rec_type":         'E' if record['type'] == 183 else 'I',
        "rec_status":       cst_status_letter.get(record['statut'], ''),
        "rec_date_prescr":  datetime.strftime(record['date_prescription'], Constants.cst_isodate)
                            if record['date_prescription'] else '',
        "rec_date_receipt": datetime.strftime(record['rec_date_receipt'], Constants.cst_dt_HMS)
                            if record['rec_date_receipt'] else '',
        "rec_date_status":  datetime.strftime(record['rec_date_vld'], Constants.cst_dt_HMS)
                            if record['rec_date_vld'] else '',
        "rec_modified":     record['rec_modified'] if record['rec_modified'] else '',
        "patient": {
            "pat_id":       record['id_patient'],
            "pat_code":     record['patient_code'] if record['patient_code'] else '',
            "pat_code_lab": record['patient_code_lab'] if record['patient_code_lab'] else '',
            "external":     External.getRefsById('PATIENT', record['id_patient']) if record['id_patient'] else [],
            "pat_resource": External.getRefsById('PATIENT_RESOURCE', record['id_patient'])
                            if record['id_patient'] else []
        },
        "prescriber": {
            "prescr_id":   record['med_prescripteur'] if record['med_prescripteur'] else 0,
            "prescr_name": record['prescriber'] if record['prescriber'] else ''
        },
        "external": External.getRefsById('RECORD', record['id_data'])
    }


class RecordList(Resource):
    log = logging.getLogger('log_services')

    @require_oauth()
    def post(self, id_pres):
        """
        List records, limited to 1000 with an empty body and 4000 with filters.

        Args:
            id_pres (int): prescriber id, 0 for every prescriber.

        Body (all optional):
            num_rec, code, code_pat, lastname, firstname: searched in the matching field.
            date_beg, date_end (str): receipt date range.
            type_rec, type_ana, stat_rec, stat_work, emer: filters.
            link_fam (list): family ids to filter by.

        Returns:
            200: list of records, type_rec 'E' external or 'I' internal.
        """
        audit_user = request.oauth_user
        args = request.get_json()

        if not args:
            args = {}

        # a prescriber only lists his own records, whatever the URL says
        if audit_user.get('usr_role') == 'P':
            user = User.getUserDetails(audit_user.get('usr_id') or 0)
            id_pres = int(user['side_account'] or 0) if user else 0
            if id_pres <= 0:
                self.log.error(Logs.fileline() + ' : RecordList ERROR prescriber account without prescriber')
                return compose_ret([], Constants.cst_content_type_json)

        l_records = Record.getRecordList(args, id_pres)

        if not l_records:
            l_records = []
            self.log.error(Logs.fileline() + ' : TRACE RecordList not found')

        for record in l_records:
            # Replace None by empty string
            for key, value in list(record.items()):
                if record[key] is None:
                    record[key] = ''

            if record['type_rec'] and record['type_rec'] == 183:
                record['type_rec'] = 'E'
            else:
                record['type_rec'] = 'I'

        self.log.info(Logs.fileline() + ' : TRACE RecordList')
        try:
            details = {"result": "SUCCESS", "id_pres": int(id_pres), "count": len(l_records) if l_records else 0}
            Audit.insertAudit(audit_user, "RecordList", "PRESCRIPTION", int(id_pres), "SUCCESS", details, "R")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : RecordList ERROR audit success err=' + str(err))
        return compose_ret(l_records, Constants.cst_content_type_json)


class RecordListFromExt(Resource):
    log = logging.getLogger('log_services')

    @require_oauth('external/record')
    def post(self, id_pres):
        """
        Same list as RecordList, for third-party applications (scope external/record).

        Args:
            id_pres (int): prescriber id, 0 for every prescriber.

        Body (all optional):
            num_rec, code, code_pat, lastname, firstname: searched in the matching field.
            date_beg, date_end (str): receipt date range.
            stat_rec (str): N, A, IA, T, IT or B (biologically validated).
            emer (str): 'Y' for emergencies only.
            type_rec, type_ana, stat_work: filters.
            link_fam (list): family ids to filter by.

        Returns:
            200: list of records, type_rec 'E' external or 'I' internal.
        """
        self.log.info(Logs.fileline() + ' : RecordListFromExt API access authorized')
        audit_user = request.oauth_user
        args = request.get_json()

        if not args:
            args = {}

        if 'stat_rec' in args and args['stat_rec']:
            if args['stat_rec'] == 'N':
                args['stat_rec'] = 181
            elif args['stat_rec'] == 'A':
                args['stat_rec'] = 182
            elif args['stat_rec'] == 'IA':
                args['stat_rec'] = 253
            elif args['stat_rec'] == 'T':
                args['stat_rec'] = 254
            elif args['stat_rec'] == 'IT':
                args['stat_rec'] = 255
            elif args['stat_rec'] == 'B':
                args['stat_rec'] = 256
            else:
                args['stat_rec'] = 0
        else:
            args['stat_rec'] = 0

        if 'emer' in args and args['emer']:
            if args['emer'] == 'Y':
                args['emer'] = 4
            else:
                args['emer'] = 0

        l_records = Record.getRecordList(args, id_pres)

        if not l_records:
            l_records = []
            self.log.error(Logs.fileline() + ' : TRACE RecordListFromExt not found')

        for record in l_records:
            # Replace None by empty string
            for key, value in list(record.items()):
                if record[key] is None:
                    record[key] = ''

            if record['type_rec'] and record['type_rec'] == 183:
                record['type_rec'] = 'E'
            else:
                record['type_rec'] = 'I'

        self.log.info(Logs.fileline() + ' : TRACE RecordListFromExt')
        try:
            details = {"result": "SUCCESS", "id_pres": int(id_pres), "count": len(l_records) if l_records else 0}
            Audit.insertAudit(audit_user, "RecordListFromExt", "PRESCRIPTION", int(id_pres), "SUCCESS", details, "R")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : RecordListFromExt ERROR audit success err=' + str(err))
        return compose_ret(l_records, Constants.cst_content_type_json, 200)


class RecordDet(Resource):
    log = logging.getLogger('log_services')

    @require_oauth()
    def get(self, id_rec):
        """
        Return one record.

        Args:
            id_rec (int): record id.

        Returns:
            200: record fields, discount translated, dates as YYYY-MM-DD or YYYY-MM-DD HH:MM, amounts as floats.
            403: record of another prescriber, asked by a prescriber.
            404: record not found.
        """
        audit_user = request.oauth_user
        record = Record.getRecord(id_rec)

        if not record:
            self.log.error(Logs.fileline() + ' : ' + 'RecordDet ERROR not found')
            try:
                details = {"result": "ERROR", "reason": "NOT_FOUND", "id_rec": int(id_rec)}
                Audit.insertAudit(audit_user, "RecordDet", "RECORD", int(id_rec), "ERROR", details, "R")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : RecordDet ERROR audit not found err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 404)

        # a prescriber only reads his own records
        if audit_user.get('usr_role') == 'P':
            user = User.getUserDetails(audit_user.get('usr_id') or 0)
            id_pres = int(user['side_account'] or 0) if user else 0
            if id_pres <= 0 or int(record['med_prescripteur'] or 0) != id_pres:
                self.log.error(Logs.fileline() + ' : RecordDet ERROR record of another prescriber id_rec=' + str(id_rec))
                return compose_ret('', Constants.cst_content_type_json, 403)

        Various.useLangDB()

        # Replace None by empty string
        for key, value in list(record.items()):
            if record[key] is None:
                record[key] = ''
            elif key == 'remise' and record[key]:
                record[key] = _(record[key].strip())

        if record['rec_date_receipt']:
            record['rec_date_receipt'] = datetime.strftime(record['rec_date_receipt'], Constants.cst_dt_HM)

        if record['date_prescription']:
            record['date_prescription'] = datetime.strftime(record['date_prescription'], Constants.cst_isodate)

        if record['rec_parcel_date']:
            record['rec_parcel_date'] = datetime.strftime(record['rec_parcel_date'], Constants.cst_dt_HM)

        if record['date_hosp']:
            record['date_hosp'] = datetime.strftime(record['date_hosp'], Constants.cst_isodate)

        if record['rec_date_vld']:
            record['rec_date_vld'] = datetime.strftime(record['rec_date_vld'], Constants.cst_dt_HM)

        if record['rec_date_save']:
            record['rec_date_save'] = datetime.strftime(record['rec_date_save'], Constants.cst_dt_HM)

        # decimal number not serializable in JSON, convert except if empty string
        if record['prix']:
            record['prix'] = float(record['prix'])
        else:
            record['prix'] = 0

        if record['remise_pourcent']:
            record['remise_pourcent'] = float(record['remise_pourcent'])
        else:
            record['remise_pourcent'] = 0

        if record['assu_pourcent']:
            record['assu_pourcent'] = float(record['assu_pourcent'])
        else:
            record['assu_pourcent'] = 0

        if record['a_payer']:
            record['a_payer'] = float(record['a_payer'])
        else:
            record['a_payer'] = 0

        self.log.info(Logs.fileline() + ' : RecordDet id_rec=' + str(id_rec))
        try:
            details = {"result": "SUCCESS", "id_rec": int(id_rec)}
            Audit.insertAudit(audit_user, "RecordDet", "RECORD", int(id_rec), "SUCCESS", details, "R")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : RecordDet ERROR audit success err=' + str(err))
        return compose_ret(record, Constants.cst_content_type_json, 200)

    @require_oauth()
    def post(self, id_rec=0):
        """
        Create a record and give it its day, month and year numbers. Records are never updated here.

        Args:
            id_rec (int): must be 0.

        Body:
            id_owner, id_patient, type, id_med, service_int, bed_num, parcel, parcel_id, comm, price,
            discount, percent_discount, percent_insurance, bill_remain, receipt_num, bill_num, stat,
            rec_custody, rec_num_int, rec_modified, rec_hosp_num: record fields, all required.
            date_record, parcel_date (str): YYYY-MM-DDTHH:MM.
            date_prescr, date_hosp (str): YYYY-MM-DD.

        Returns:
            200: id_rec.
            400: a field is missing.
            405: id_rec is not 0.
            500: insertion failed.
        """
        audit_user = request.oauth_user

        # Only a user allowed to create requests creates a record
        if not User.hasRight(audit_user, 'RECORD_11', 'RECORD_12'):
            self.log.error(Logs.fileline() + ' : RecordDet ERROR forbidden')
            return compose_ret('', Constants.cst_content_type_json, 403)
        args = request.get_json(silent=True) or {}

        if int(id_rec) != 0:
            self.log.error(Logs.fileline() + ' : RecordDet ERROR update not supported')
            try:
                details = {"result": "ERROR", "reason": "UPDATE_NOT_SUPPORTED", "id_rec": int(id_rec)}
                Audit.insertAudit(audit_user, "RecordDet", "RECORD", int(id_rec), "ERROR", details, "U")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : RecordDet ERROR audit update not supported err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 405)

        if 'id_owner' not in args or 'type' not in args or 'date_record' not in args or 'id_med' not in args or \
           'date_prescr' not in args or 'service_int' not in args or 'bed_num' not in args or 'parcel_id' not in args or \
           'parcel_date' not in args or 'comm' not in args or 'parcel' not in args or 'date_hosp' not in args or \
           'price' not in args or 'discount' not in args or 'percent_discount' not in args or \
           'percent_insurance' not in args or 'bill_remain' not in args or 'receipt_num' not in args or \
           'bill_num' not in args or 'stat' not in args or 'id_patient' not in args or 'rec_custody' not in args or \
           'rec_num_int' not in args or 'rec_modified' not in args or 'rec_hosp_num' not in args:
            self.log.error(Logs.fileline() + ' : RecordDet ERROR args missing')
            try:
                details = {"result": "ERROR", "reason": "ARGS_MISSING", "id_rec": int(id_rec)}
                Audit.insertAudit(audit_user, "RecordDet", "RECORD", int(id_rec) if int(id_rec) > 0 else None, "ERROR", details, "C")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : RecordDet ERROR audit args missing err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 400)

        # Insert Record
        if id_rec == 0:
            args['date_record'] = datetime.strptime(args['date_record'], Constants.cst_dt_ext_HM)
            args['date_prescr'] = datetime.strptime(args['date_prescr'], Constants.cst_isodate)

            if args['parcel_date']:
                args['parcel_date'] = datetime.strptime(args['parcel_date'], Constants.cst_dt_ext_HM)

            if args['date_hosp']:
                args['date_hosp'] = datetime.strptime(args['date_hosp'], Constants.cst_isodate)

            # Increases num_dos_jour, num_dos_an and num_dos_mois
            # num_dos_jour = yyyymmddXXXX +1 if same day
            # num_dos_mois = yyyymmXXXX   +1 if same month
            # num_dos_an   = yyyyXXXXXX   +1 if same year

            num_dos = Various.getLastNumDos()

            if not num_dos:
                self.log.error(Logs.fileline() + ' : RecordDet num_dos not found, first num_dos')
                date_now = datetime.now().strftime("%Y%m%d")
                num_dos = {}
                num_dos['num_dos_jour'] = date_now + '0000'
                num_dos['num_dos_mois'] = date_now[:6] + '0000'
                num_dos['num_dos_an']   = date_now[:4] + '000000'

            num_dos_jour = num_dos['num_dos_jour']
            num_dos_mois = num_dos['num_dos_mois']
            num_dos_an   = num_dos['num_dos_an']

            date_now = datetime.now().strftime("%Y%m%d")

            date_record = args['date_record'].strftime("%Y%m%d")

            # Different day so we start a new number
            if num_dos_jour[:8] != date_now:
                self.log.info(Logs.fileline() + ' : DEBUG RecordDet num_dos_jour [' + str(num_dos_jour[:8]) + '] != date_now [' + str(date_now) + ']')
                num_dos_jour = date_record + '0001'
            else:
                num_jour  = num_dos_jour[8:]
                num_jour  = int(num_jour)
                num_jour += 1
                num_jour  = str(num_jour).rjust(4, '0')

                num_dos_jour = date_record + num_jour

            # Different month so we start a new number
            if num_dos_mois[:6] != date_now[:6]:
                self.log.info(Logs.fileline() + ' : DEBUG RecordDet num_dos_mois [' + str(num_dos_mois[:6]) + '] != date_now [' + str(date_now) + ']')
                num_dos_mois = date_record[:6] + '0001'
            else:
                num_mois  = num_dos_mois[6:]
                num_mois  = int(num_mois)
                num_mois += 1
                num_mois  = str(num_mois).rjust(4, '0')

                num_dos_mois = date_record[:6] + num_mois

            # Different year so we start a new number
            if num_dos_an[:4] != date_now[:4]:
                self.log.info(Logs.fileline() + ' : DEBUG RecordDet num_dos_an [' + str(num_dos_an[:4]) + '] != date_now[' + str(date_now) + ']')
                num_dos_an = date_record[:4] + '000001'
            else:
                num_an  = num_dos_an[4:]
                num_an  = int(num_an)
                num_an += 1
                num_an  = str(num_an).rjust(6, '0')

                num_dos_an = date_record[:4] + num_an

            ret = Record.insertRecord(id_owner=args['id_owner'],
                                      id_patient=args['id_patient'],
                                      type=args['type'],
                                      rec_date_receipt=args['date_record'],
                                      num_dos_jour=num_dos_jour,
                                      num_dos_an=num_dos_an,
                                      med_prescripteur=args['id_med'],
                                      date_prescription=args['date_prescr'],
                                      service_interne=args['service_int'],
                                      num_lit=args['bed_num'],
                                      id_colis=args['parcel_id'],
                                      rec_parcel_date=args['parcel_date'],
                                      rc=args['comm'],
                                      colis=args['parcel'],
                                      prix=args['price'],
                                      remise=args['discount'],
                                      remise_pourcent=args['percent_discount'],
                                      assu_pourcent=args['percent_insurance'],
                                      a_payer=args['bill_remain'],
                                      num_quittance=args['receipt_num'],
                                      num_fact=args['bill_num'],
                                      statut=args['stat'],
                                      num_dos_mois=num_dos_mois,
                                      date_hosp=args['date_hosp'],
                                      rec_custody=args['rec_custody'],
                                      rec_num_int=args['rec_num_int'],
                                      rec_modified=args['rec_modified'],
                                      rec_hosp_num=args['rec_hosp_num'])

            if ret <= 0:
                self.log.error(Logs.alert() + ' : RecordDet ERROR  insert')
                try:
                    details = {"result": "ERROR", "reason": "INSERT_RECORD_FAILED", "id_rec": int(id_rec),
                               "id_owner": args.get("id_owner"), "id_patient": args.get("id_patient"),
                               "type": args.get("type"), "stat": args.get("stat")}
                    Audit.insertAudit(audit_user, "RecordDet", "RECORD", int(id_rec) if int(id_rec) > 0 else None, "ERROR", details, "C")
                except Exception as err:
                    self.log.error(Logs.fileline() + ' : RecordDet ERROR audit insertRecord err=' + str(err))
                return compose_ret('', Constants.cst_content_type_json, 500)

            res = {}
            res['id_rec'] = ret

            # insert in sigl_pj_sequence num_dos_jour
            pattern = num_dos_jour[:8] + "%04d"  # make pattern for table
            end_num = int(num_dos_jour[8:])      # get end number without 0
            ret = Record.insertPjSequence("numdosjour", pattern, end_num)

            if ret <= 0:
                self.log.error(Logs.alert() + ' : RecordDet ERROR insertPjSequence numdosjour')

            # insert in sigl_pj_sequence num_dos_an
            pattern = num_dos_an[:4] + "%06d"
            end_num = int(num_dos_an[4:])
            ret = Record.insertPjSequence("numdosan", pattern, end_num)

            if ret <= 0:
                self.log.error(Logs.alert() + ' : RecordDet ERROR insertPjSequence numdosan')

            # insert in sigl_pj_sequence num_dos_mois
            pattern = num_dos_mois[:6] + "%04d"
            end_num = int(num_dos_mois[6:])
            ret = Record.insertPjSequence("numdosmois", pattern, end_num)

            if ret <= 0:
                self.log.error(Logs.alert() + ' : RecordDet ERROR insertPjSequence numdosmois')

        self.log.info(Logs.fileline() + ' : TRACE RecordDet id_rec=' + str(res['id_rec']))
        try:
            details = {"result": "SUCCESS", "id_rec": int(res.get("id_rec") or 0),
                       "id_owner": args.get("id_owner"), "id_patient": args.get("id_patient"),
                       "type": args.get("type"), "stat": args.get("stat"),
                       "num_dos_jour": num_dos_jour, "num_dos_mois": num_dos_mois, "num_dos_an": num_dos_an}
            Audit.insertAudit(audit_user, "RecordDet", "RECORD", int(res.get("id_rec") or 0), "SUCCESS", details, "C")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : RecordDet ERROR audit success err=' + str(err))
        return compose_ret(res, Constants.cst_content_type_json)

    @require_oauth()
    def delete(self, id_rec):
        """
        Delete a record with its reports, documents, results, validations, analyses and samples.
        Each step is its own statement: a failure leaves the steps before it done.

        Args:
            id_rec (int): record id.

        Returns:
            200: empty body.
            500: a deletion failed.
        """
        audit_user = request.oauth_user

        # Only a user allowed to delete records deletes one
        if not User.hasRight(audit_user, 'RECORD_4'):
            self.log.error(Logs.fileline() + ' : RecordDet ERROR forbidden')
            return compose_ret('', Constants.cst_content_type_json, 403)
        # delete sigl_11_data with id_dos = id_rec
        ret = File.deleteFileReportByRecord(id_rec)

        if not ret:
            self.log.error(Logs.fileline() + ' : TRACE RecordDet delete FileReport ERROR')
            try:
                details = {"result": "ERROR", "reason": "DELETE_FILE_REPORT_FAILED", "id_rec": int(id_rec)}
                Audit.insertAudit(audit_user, "RecordDetDelete", "RECORD", int(id_rec), "ERROR", details, "D")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : RecordDet delete ERROR audit FileReport err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 500)

        # delete sigl_dos_valisedoc__file_data with id_ext = id_rec
        ret = File.deleteFileDocByRecord(id_rec)

        if not ret:
            self.log.error(Logs.fileline() + ' : TRACE RecordDet delete FileDoc ERROR')
            try:
                details = {"result": "ERROR", "reason": "DELETE_FILE_DOC_FAILED", "id_rec": int(id_rec)}
                Audit.insertAudit(audit_user, "RecordDetDelete", "RECORD", int(id_rec), "ERROR", details, "D")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : RecordDet delete ERROR audit FileDoc err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 500)

        # load result requested with id_rec to get list of id_data
        l_res = Result.getResultRecord(id_rec)

        for res in l_res:
            # delete sigl_10_data with id_resultat = id_data list
            ret = Result.deleteValidationByResult(res['id_res'])

            if not ret:
                self.log.error(Logs.fileline() + ' : TRACE RecordDet delete Validation ERROR')
                try:
                    details = {"result": "ERROR", "reason": "DELETE_VALIDATION_FAILED", "id_rec": int(id_rec)}
                    Audit.insertAudit(audit_user, "RecordDetDelete", "RECORD", int(id_rec), "ERROR", details, "D")
                except Exception as err:
                    self.log.error(Logs.fileline() + ' : RecordDet delete ERROR audit validation err=' + str(err))
                return compose_ret('', Constants.cst_content_type_json, 500)

            # delete sigl_09_data with id_resultat = id_res
            ret = Result.deleteResult(res['id_res'])

            if not ret:
                self.log.error(Logs.fileline() + ' : TRACE RecordDet delete Result ERROR')
                try:
                    details = {"result": "ERROR", "reason": "DELETE_RESULT_FAILED", "id_rec": int(id_rec)}
                    Audit.insertAudit(audit_user, "RecordDetDelete", "RECORD", int(id_rec), "ERROR", details, "D")
                except Exception as err:
                    self.log.error(Logs.fileline() + ' : RecordDet delete ERROR audit Result err=' + str(err))
                return compose_ret('', Constants.cst_content_type_json, 500)

        # delete sigl_04_data with id_dos = id_rec
        ret = Analysis.deleteAnalysisByRecord(id_rec)

        if not ret:
            self.log.error(Logs.fileline() + ' : TRACE RecordDet delete Analysis ERROR')
            try:
                details = {"result": "ERROR", "reason": "DELETE_ANALYSIS_FAILED", "id_rec": int(id_rec)}
                Audit.insertAudit(audit_user, "RecordDetDelete", "RECORD", int(id_rec), "ERROR", details, "D")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : RecordDet delete ERROR audit Analysis err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 500)

        # delete sigl_01_data with id_dos = id_rec
        ret = Product.deleteProductByRecord(id_rec)

        if not ret:
            self.log.error(Logs.fileline() + ' : TRACE RecordDet delete Product ERROR')
            try:
                details = {"result": "ERROR", "reason": "DELETE_PRODUCT_FAILED", "id_rec": int(id_rec)}
                Audit.insertAudit(audit_user, "RecordDetDelete", "RECORD", int(id_rec), "ERROR", details, "D")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : RecordDet delete ERROR audit Product err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 500)

        # delete sigl_02_data with id_data = id_rec
        ret = Record.deleteRecord(id_rec)

        if not ret:
            self.log.error(Logs.fileline() + ' : TRACE RecordDet delete Record ERROR')
            try:
                details = {"result": "ERROR", "reason": "DELETE_RECORD_FAILED", "id_rec": int(id_rec)}
                Audit.insertAudit(audit_user, "RecordDetDelete", "RECORD", int(id_rec), "ERROR", details, "D")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : RecordDet delete ERROR audit Record err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 500)

        self.log.info(Logs.fileline() + ' : TRACE RecordDet delete')
        try:
            details = {"result": "SUCCESS", "id_rec": int(id_rec)}
            Audit.insertAudit(audit_user, "RecordDetDelete", "RECORD", int(id_rec), "SUCCESS", details, "D")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : RecordDet delete ERROR audit success err=' + str(err))
        return compose_ret('', Constants.cst_content_type_json)


class RecordDetFromExt(Resource):
    log = logging.getLogger('log_services')

    @require_oauth('external/record')
    def get(self, id_rec):
        """
        Return one record for third-party applications (scope external/record).

        Args:
            id_rec (int): record id.

        Returns:
            200: rec_id, rec_num, rec_type 'E' or 'I', rec_status (N, A, IA, T, IT or B), rec_date_prescr,
                 rec_date_receipt, rec_date_status (last status change), rec_modified, patient, prescriber,
                 ana_list and external.
            404: record not found.
        """
        audit_user = request.oauth_user

        self.log.info(Logs.fileline() + ' : RecordDetFromExt API access authorized')
        record = Record.getRecordForExchange(id_rec)

        if not record:
            self.log.error(Logs.fileline() + ' : RecordDetFromExt ERROR not found id_rec=' + str(id_rec))
            try:
                details = {"result": "ERROR", "reason": "NOT_FOUND", "id_rec": int(id_rec)}
                Audit.insertAudit(audit_user, "RecordDetFromExtGet", "RECORD", int(id_rec), "ERROR", details, "R")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : RecordDetFromExt ERROR audit not found err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 404)

        l_res = record_for_exchange(record)
        l_ana = []

        for ana in Record.getReqAnalysisForExchange(id_rec):
            l_ana.append(analysis_for_exchange(ana))

        l_res["ana_list"] = l_ana

        self.log.info(Logs.fileline() + ' : RecordDetFromExt id_rec=' + str(id_rec))
        try:
            details = {"result": "SUCCESS", "action": "VIEW", "id_rec": int(id_rec),
                       "count_analysis": len(l_ana)}
            Audit.insertAudit(audit_user, "RecordDetFromExtGet", "RECORD", int(id_rec), "SUCCESS", details, "R")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : RecordDetFromExt ERROR audit success err=' + str(err))
        return compose_ret(l_res, Constants.cst_content_type_json, 200)

    @require_oauth('external/record')
    def post(self, id_rec=0):
        """
        Create a complete record sent by a third-party application (scope external/record): patient and
        prescriber are found or created, then the record, its analyses, sampling acts, samples, empty
        results and administrative validation. Analyses are checked before anything is written.

        Args:
            id_rec (int): not used.

        Body:
            patient (dict): pat_* fields, found by external reference, codes or identity.
            prescriber (dict): prescr_* fields, found by code or identity.
            record (dict): rec_* fields, rec_type, rec_date and rec_date_prescr required.
            ana_list (list): analyses by ana_code or ana_loinc, with ana_emer, ana_req and ana_out.
            samp_list (list): samples with samp_ana, samp_type, samp_code, samp_status...
            external (dict, optional): system, record, patient and patient_resource references, kept in
                external_ref. patient is the business number, patient_resource the id of the resource.
                Each analysis of ana_list may carry its own ana_ref_ext, kept the same way.

        Returns:
            200: id of the new record.
            400: body or a required field missing, or unknown samp_type, with an error message.
            404: analysis or sampling act not found, with an error message.
            409: external record reference already used.
            500: database write failed, with an error message. What was written before stays.
        """
        self.log.info(Logs.fileline() + ' : RecordDetFromExt API access authorized')
        audit_user = request.oauth_user

        # Parse JSON body
        args = request.get_json(silent=True)
        if not args:
            self.log.error(Logs.alert() + ' : RecordDetFromExt ERROR JSON body missing')
            err = {"error": "JSON body required"}
            try:
                details = {"result": "ERROR", "reason": "JSON_BODY_MISSING"}
                Audit.insertAudit(audit_user, "RecordDetFromExt", "RECORD", None, "ERROR", details, "C")
            except Exception as err2:
                self.log.error(Logs.fileline() + ' : RecordDetFromExt ERROR audit json missing err=' + str(err2))
            return compose_ret(err, Constants.cst_content_type_json, 400)

        # --- DEFAULT VALUE ---
        price_act = Various.getDefaultValue('prix_acte')
        price_act = int(price_act['value'])  # > 0
        hosp_bill = Various.getDefaultValue('facturation_pat_hosp')
        hosp_bill = int(hosp_bill['value'])  # 1 or 0

        # --- EXTERNAL REFERENCE ---
        # References of the external system, kept in external_ref, never in a field filled by the laboratory
        ext_system  = args['external'].get('system', '') if 'external' in args else ''
        ext_ref     = args['external'].get('record', '') if 'external' in args else ''
        ext_pat_ref = args['external'].get('patient', '') if 'external' in args else ''
        ext_pat_res = args['external'].get('patient_resource', '') if 'external' in args else ''

        if ext_system and ext_ref and External.getIdByRef(ext_system, 'RECORD', ext_ref) > 0:
            self.log.error(Logs.alert() + ' : RecordDetFromExt ERROR external reference already used')
            err = {"error": "external reference already used"}
            try:
                details = {"result": "ERROR", "reason": "EXTERNAL_REF_ALREADY_USED",
                           "system": str(ext_system), "ref": str(ext_ref)}
                Audit.insertAudit(audit_user, "RecordDetFromExt", "RECORD", None, "ERROR", details, "C")
            except Exception as err2:
                self.log.error(Logs.fileline() + ' : RecordDetFromExt ERROR audit external ref err=' + str(err2))
            return compose_ret(err, Constants.cst_content_type_json, 409)

        # --- ANALYSIS CHECK ---
        # Analyses are resolved before anything is written: an unknown one used to leave
        # an empty record, and sometimes a patient and a prescriber, behind it
        d_ana_found = {}

        for ana in args['ana_list']:
            if not ana.get('ana_code') and not ana.get('ana_loinc'):
                self.log.error(Logs.alert() + ' : RecordDetFromExt ERROR ana_list missing args')
                err = {"error": "missing ana_code and ana_loinc"}
                try:
                    details = {"result": "ERROR", "reason": "ANA_CODE_MISSING"}
                    Audit.insertAudit(audit_user, "RecordDetFromExt", "RECORD", None, "ERROR", details, "C")
                except Exception as err2:
                    self.log.error(Logs.fileline() + ' : RecordDetFromExt ERROR audit ana_code missing err=' + str(err2))
                return compose_ret(err, Constants.cst_content_type_json, 400)

            if ana['ana_code']:
                tmp_ana = Analysis.getAnalysisByCode(ana['ana_code'])
                ana_ref = ana['ana_code']
            else:
                # The external system knows the analysis by its LOINC code only
                tmp_ana = Analysis.getAnalysisByLoinc(ana['ana_loinc'])
                ana_ref = ana['ana_loinc']

                if tmp_ana:
                    ana['ana_code'] = tmp_ana['code']

            if not tmp_ana:
                self.log.error(Logs.alert() + ' : RecordDetFromExt ERROR analysis not found with code : ' + Logs.clean(ana_ref))
                err = {"error": "analysis not found with code = " + str(ana_ref)}
                try:
                    details = {"result": "ERROR", "reason": "ANALYSIS_NOT_FOUND", "ana_code": str(ana_ref)}
                    Audit.insertAudit(audit_user, "RecordDetFromExt", "RECORD", None, "ERROR", details, "C")
                except Exception as err2:
                    self.log.error(Logs.fileline() + ' : RecordDetFromExt ERROR audit analysis not found err=' + str(err2))
                return compose_ret(err, Constants.cst_content_type_json, 404)

            d_ana_found[ana['ana_code']] = tmp_ana

        # --- PATIENT ---
        patient = args['patient']
        id_pat  = 0

        # check if patient is already linked to the external system, then by code
        id_pat_ext = External.getIdByRef(ext_system, 'PATIENT', ext_pat_ref) if ext_system and ext_pat_ref else 0

        if id_pat_ext > 0:
            pat = Patient.getPatient(id_pat_ext)
        else:
            pat = Patient.getPatientByCode(patient['pat_code'], patient['pat_code_lab'])

        if not pat:
            if not (patient['pat_name'] and patient['pat_firstname'] and patient['pat_sex']) and \
               not (patient['pat_birth'] or (not patient['pat_age'] and patient['pat_age_unit'])) and \
               patient['pat_anonymous'] == 'N':
                self.log.error(Logs.alert() + ' : RecordDetFromExt ERROR no patient indentity')
                err = {"error": "missing pat_name, pat_firstname, pat_sex, pat_birth or pat_age and pat_age_unit"}
                try:
                    details = {"result": "ERROR", "reason": "PATIENT_IDENTITY_MISSING"}
                    Audit.insertAudit(audit_user, "RecordDetFromExt", "PATIENT", None, "ERROR", details, "C")
                except Exception as err2:
                    self.log.error(Logs.fileline() + ' : RecordDetFromExt ERROR audit patient identity err=' + str(err2))
                return compose_ret(err, Constants.cst_content_type_json, 400)

            # check if patient exists by some infos
            pat = Patient.getPatientByIdentity(patient['pat_name'], patient['pat_firstname'],
                                               patient['pat_sex'], patient['pat_birth'],
                                               patient['pat_age'], patient['pat_age_unit'])

            if patient['pat_anonymous'] == 'Y':
                patient['pat_anonymous'] = 4
            else:
                patient['pat_anonymous'] = 5

            if patient['pat_date_approx'] == 'Y':
                patient['pat_date_approx'] = 4
            else:
                patient['pat_date_approx'] = 5

            if patient['pat_sex'] == 'M':
                patient['pat_sex'] = 1
            elif patient['pat_sex'] == 'F':
                patient['pat_sex'] = 2
            else:
                patient['pat_sex'] = 3

            if patient['pat_age_unit'] == 'D':
                patient['pat_age_unit'] = 1034
            elif patient['pat_age_unit'] == 'W':
                patient['pat_age_unit'] = 1035
            elif patient['pat_age_unit'] == 'M':
                patient['pat_age_unit'] = 1036
            else:
                patient['pat_age_unit'] = 1037

            if patient['pat_blood_group'] == 'A':
                patient['pat_blood_group'] = 901
            elif patient['pat_blood_group'] == 'B':
                patient['pat_blood_group'] = 902
            elif patient['pat_blood_group'] == 'AB':
                patient['pat_blood_group'] = 903
            elif patient['pat_blood_group'] == 'O':
                patient['pat_blood_group'] = 904
            else:
                patient['pat_blood_group'] = 0

            if patient['pat_blood_rhesus'] == '+':
                patient['pat_blood_rhesus'] = 232
            elif patient['pat_blood_rhesus'] == '-':
                patient['pat_blood_rhesus'] = 233
            else:
                patient['pat_blood_rhesus'] = 0

            if not pat:
                # generate a code
                patient['pat_code'] = Patient.newPatientCode()

                # a birth date without an age: the age is computed here, the screens show the stored one
                if patient['pat_birth'] and not int(patient['pat_age'] or 0):
                    try:
                        born = datetime.strptime(str(patient['pat_birth'])[:10], Constants.cst_isodate).date()
                    except ValueError:
                        born = None

                    if born:
                        age, unit = Patient.computeAge(born)

                        if age is not None:
                            patient['pat_age']      = age
                            patient['pat_age_unit'] = unit

                # only an age given: store an estimated birth date flagged as approximate
                if not patient['pat_birth']:
                    patient['pat_birth'] = Patient.estimateBirth(patient['pat_age'], patient['pat_age_unit'])
                    if patient['pat_birth']:
                        patient['pat_date_approx'] = 4

                # insert new patient
                id_pat = Patient.insertPatient(id_owner=0,
                                               anonyme=patient['pat_anonymous'],
                                               code=patient['pat_code'],
                                               code_patient=patient['pat_code_lab'],
                                               nom=patient['pat_name'],
                                               prenom=patient['pat_firstname'],
                                               ddn=patient['pat_birth'],
                                               sexe=patient['pat_sex'],
                                               adresse=patient['pat_address'],
                                               cp=patient['pat_zipcode'],
                                               ville=patient['pat_city'],
                                               tel=patient['pat_phone1'],
                                               phone2=patient['pat_phone2'],
                                               profession=patient['pat_job'],
                                               nom_jf=patient['pat_maiden_name'],
                                               quartier=patient['pat_area'],
                                               bp=patient['pat_pbox'],
                                               ddn_approx=patient['pat_date_approx'],
                                               age=patient['pat_age'],
                                               unite=patient['pat_age_unit'],
                                               midname=patient['pat_middle_name'],
                                               nationality=patient['pat_nationality'],
                                               resident=patient['pat_resident'],
                                               blood_group=patient['pat_blood_group'],
                                               blood_rhesus=patient['pat_blood_rhesus'])

                if id_pat <= 0:
                    self.log.error(Logs.alert() + ' : RecordDetFromExt ERROR insertPatient')
                    err = {"error": "insertPatient SQL error"}
                    try:
                        details = {"result": "ERROR", "reason": "INSERT_PATIENT_FAILED",
                                   "pat_code": patient.get("pat_code"), "pat_code_lab": patient.get("pat_code_lab"),
                                   "pat_name": patient.get("pat_name"), "pat_firstname": patient.get("pat_firstname")}
                        Audit.insertAudit(audit_user, "RecordDetFromExt", "PATIENT", None, "ERROR", details, "C")
                    except Exception as err2:
                        self.log.error(Logs.fileline() + ' : RecordDetFromExt ERROR audit insert patient err=' + str(err2))
                    return compose_ret(err, Constants.cst_content_type_json, 500)
            else:
                # Patient found on its identity, keep its id for the record and the external link
                id_pat = pat['id_data']
        else:
            id_pat = pat['id_data']

        # --- PRESCRIBER ---
        doctor = args['prescriber']
        id_doc = 0

        # check if doctor exists by code
        doc = Doctor.getDoctorByCode(doctor['prescr_code'])

        if not doc:
            if doctor['prescr_name'] and doctor['prescr_firstname']:
                # check if doctor exists by some infos
                doc = Doctor.getDoctorByIdentity(doctor['prescr_name'], doctor['prescr_firstname'])

                if doctor['prescr_title'] == 'MA':
                    doctor['prescr_title'] = 261
                elif doctor['prescr_title'] == 'SI':
                    doctor['prescr_title'] = 260
                elif doctor['prescr_title'] == 'MI':
                    doctor['prescr_title'] = 262
                elif doctor['prescr_title'] == 'DO':
                    doctor['prescr_title'] = 263
                elif doctor['prescr_title'] == 'PR':
                    doctor['prescr_title'] = 264
                else:
                    doctor['prescr_title'] = 0

                if doctor['prescr_spe'] == 'ALL':
                    doctor['prescr_spe'] = 186
                elif doctor['prescr_spe'] == 'ANDR':
                    doctor['prescr_spe'] = 187
                elif doctor['prescr_spe'] == 'ANAT':
                    doctor['prescr_spe'] = 189
                elif doctor['prescr_spe'] == 'ANES':
                    doctor['prescr_spe'] = 190
                elif doctor['prescr_spe'] == 'CANC':
                    doctor['prescr_spe'] = 192
                elif doctor['prescr_spe'] == 'CARD':
                    doctor['prescr_spe'] = 193
                elif doctor['prescr_spe'] == 'SURG':
                    doctor['prescr_spe'] = 194
                elif doctor['prescr_spe'] == 'DERM':
                    doctor['prescr_spe'] = 195
                elif doctor['prescr_spe'] == 'ENDO':
                    doctor['prescr_spe'] = 196
                elif doctor['prescr_spe'] == 'GAST':
                    doctor['prescr_spe'] = 197
                elif doctor['prescr_spe'] == 'GENE':
                    doctor['prescr_spe'] = 198
                elif doctor['prescr_spe'] == 'GERA':
                    doctor['prescr_spe'] = 199
                elif doctor['prescr_spe'] == 'GYNE':
                    doctor['prescr_spe'] = 200
                elif doctor['prescr_spe'] == 'HEMA':
                    doctor['prescr_spe'] = 201
                elif doctor['prescr_spe'] == 'INF':
                    doctor['prescr_spe'] = 202
                elif doctor['prescr_spe'] == 'GEN':
                    doctor['prescr_spe'] = 204
                elif doctor['prescr_spe'] == 'EMER':
                    doctor['prescr_spe'] = 205
                elif doctor['prescr_spe'] == 'NUTR':
                    doctor['prescr_spe'] = 207
                elif doctor['prescr_spe'] == 'NEPH':
                    doctor['prescr_spe'] = 208
                elif doctor['prescr_spe'] == 'ONCO':
                    doctor['prescr_spe'] = 211
                elif doctor['prescr_spe'] == 'OPHT':
                    doctor['prescr_spe'] = 212
                elif doctor['prescr_spe'] == 'OTO':
                    doctor['prescr_spe'] = 213
                elif doctor['prescr_spe'] == 'PEDI':
                    doctor['prescr_spe'] = 215
                elif doctor['prescr_spe'] == 'CHPS':
                    doctor['prescr_spe'] = 216
                elif doctor['prescr_spe'] == 'PSY':
                    doctor['prescr_spe'] = 217
                elif doctor['prescr_spe'] == 'RADIO':
                    doctor['prescr_spe'] = 219
                elif doctor['prescr_spe'] == 'RHEU':
                    doctor['prescr_spe'] = 220
                elif doctor['prescr_spe'] == 'DENT':
                    doctor['prescr_spe'] = 225
                elif doctor['prescr_spe'] == 'UROL':
                    doctor['prescr_spe'] = 222
                elif doctor['prescr_spe'] == 'ORTH':
                    doctor['prescr_spe'] = 1006
                elif doctor['prescr_spe'] == 'NURS':
                    doctor['prescr_spe'] = 1007
                elif doctor['prescr_spe'] == 'MIDW':
                    doctor['prescr_spe'] = 1008
                elif doctor['prescr_spe'] == 'PULM':
                    doctor['prescr_spe'] = 1009
                elif doctor['prescr_spe'] == 'INT':
                    doctor['prescr_spe'] = 1010
                else:
                    doctor['prescr_spe'] = 0

                if not doc:
                    id_doc = Doctor.insertDoctor(id_owner=0,
                                                 code=doctor['prescr_code'],
                                                 nom=doctor['prescr_name'],
                                                 prenom=doctor['prescr_firstname'],
                                                 ville=doctor['prescr_city'],
                                                 facility=doctor['prescr_workplace'],
                                                 specialite=doctor['prescr_spe'],
                                                 tel=doctor['prescr_phone'],
                                                 email=doctor['prescr_email'],
                                                 titre=doctor['prescr_title'],
                                                 initiale=doctor['prescr_initial'],
                                                 service=doctor['prescr_service'],
                                                 adresse=doctor['prescr_address'],
                                                 mobile=doctor['prescr_mobile'],
                                                 fax=doctor['prescr_fax'],
                                                 zipcity=doctor['prescr_zipcode'])

                    if id_doc <= 0:
                        self.log.error(Logs.alert() + ' : RecordDetFromExt ERROR insertDoctor')
                        err = {"error": "insertDoctor SQL error"}
                        try:
                            details = {"result": "ERROR", "reason": "INSERT_DOCTOR_FAILED",
                                       "prescr_code": doctor.get("prescr_code")}
                            Audit.insertAudit(audit_user, "RecordDetFromExt", "DOCTOR", None, "ERROR", details, "C")
                        except Exception as err2:
                            self.log.error(Logs.fileline() + ' : RecordDetFromExt ERROR audit insert doctor err=' + str(err2))
                        return compose_ret(err, Constants.cst_content_type_json, 500)
                else:
                    # Prescriber found on its identity, keep its id for the record
                    id_doc = doc['id_data']
        else:
            id_doc = doc['id_data']

        # --- RECORD ---
        record = args['record']
        id_rec = 0

        if not (record['rec_type'] and record['rec_date'] and record['rec_date_prescr']):
            self.log.error(Logs.alert() + ' : RecordDetFromExt ERROR record missing args')
            err = {"error": "missing rec_type, rec_date or rec_date_prescr"}
            try:
                details = {"result": "ERROR", "reason": "RECORD_ARGS_MISSING"}
                Audit.insertAudit(audit_user, "RecordDetFromExtInsertRecord", "RECORD", None, "ERROR", details, "C")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : RecordDetFromExt ERROR audit insert record err=' + str(err))
            return compose_ret(err, Constants.cst_content_type_json, 400)

        rec_parcel = 5  # No

        if record['rec_parcel_id'] or record['rec_parcel_date']:
            rec_parcel = 4  # Yes

        # Increases num_dos_jour, num_dos_an and num_dos_mois
        # num_dos_jour = yyyymmddXXXX +1 if same day
        # num_dos_mois = yyyymmXXXX   +1 if same month
        # num_dos_an   = yyyyXXXXXX   +1 if same year

        num_dos = Various.getLastNumDos()

        if not num_dos:
            self.log.info(Logs.fileline() + ' : RecordDetFromExt num_dos not found, first num_dos')
            date_now = datetime.now().strftime("%Y%m%d")
            num_dos = {}
            num_dos['num_dos_jour'] = date_now + '0000'
            num_dos['num_dos_mois'] = date_now[:6] + '0000'
            num_dos['num_dos_an']   = date_now[:4] + '000000'

        num_dos_jour = num_dos['num_dos_jour']
        num_dos_mois = num_dos['num_dos_mois']
        num_dos_an   = num_dos['num_dos_an']

        date_now = datetime.now().strftime("%Y%m%d")

        date_record = datetime.strptime(record['rec_date'][:16], Constants.cst_dt_ext_HM)
        date_record = date_record.strftime("%Y%m%d")

        # Different day so we start a new number
        if num_dos_jour[:8] != date_now:
            self.log.info(Logs.fileline() + ' : DEBUG RecordDetFromExt num_dos_jour [' + str(num_dos_jour[:8]) + '] != date_now [' + str(date_now) + ']')
            num_dos_jour = date_record + '0001'
        else:
            num_jour  = num_dos_jour[8:]
            num_jour  = int(num_jour)
            num_jour += 1
            num_jour  = str(num_jour).rjust(4, '0')

            num_dos_jour = date_record + num_jour

        # Different month so we start a new number
        if num_dos_mois[:6] != date_now[:6]:
            self.log.info(Logs.fileline() + ' : DEBUG RecordDetFromExt num_dos_mois [' + str(num_dos_mois[:6]) + '] != date_now [' + str(date_now) + ']')
            num_dos_mois = date_record[:6] + '0001'
        else:
            num_mois  = num_dos_mois[6:]
            num_mois  = int(num_mois)
            num_mois += 1
            num_mois  = str(num_mois).rjust(4, '0')

            num_dos_mois = date_record[:6] + num_mois

        # Different year so we start a new number
        if num_dos_an[:4] != date_now[:4]:
            self.log.info(Logs.fileline() + ' : DEBUG RecordDetFromExt num_dos_an [' + str(num_dos_an[:4]) + '] != date_now[' + str(date_now) + ']')
            num_dos_an = date_record[:4] + '000001'
        else:
            num_an  = num_dos_an[4:]
            num_an  = int(num_an)
            num_an += 1
            num_an  = str(num_an).rjust(6, '0')

            num_dos_an = date_record[:4] + num_an

        if record['rec_invoice_discount'] == 'S':
            record['rec_invoice_discount'] = 267
        elif record['rec_invoice_discount'] == 'E':
            record['rec_invoice_discount'] = 268
        elif record['rec_invoice_discount'] == 'O':
            record['rec_invoice_discount'] = 269
        else:
            record['rec_invoice_discount'] = 0

        if record['rec_type'] == 'I':
            record['rec_type'] = 184
        else:
            record['rec_type'] = 183

        id_rec = Record.insertRecord(id_owner=0,
                                     id_patient=id_pat,
                                     type=record['rec_type'],
                                     rec_date_receipt=record['rec_date'][:16],
                                     num_dos_jour=num_dos_jour,
                                     num_dos_an=num_dos_an,
                                     med_prescripteur=id_doc,
                                     date_prescription=record['rec_date_prescr'],
                                     service_interne=record['rec_int_service'],
                                     num_lit=record['rec_bed_num'],
                                     id_colis=record['rec_parcel_id'],
                                     rec_parcel_date=record['rec_parcel_date'],
                                     rc=record['rec_comm'],
                                     colis=rec_parcel,
                                     prix=0,
                                     remise=record['rec_invoice_discount'],
                                     remise_pourcent=record['rec_percent_discount'],
                                     assu_pourcent=record['rec_insurance_cover'],
                                     a_payer=0,
                                     num_quittance=record['rec_receipt_num'],
                                     num_fact='',
                                     statut=181,
                                     num_dos_mois=num_dos_mois,
                                     date_hosp=record['rec_date_hosp'],
                                     rec_custody=record['rec_custody'],
                                     rec_num_int=record['rec_num_int'],
                                     rec_modified='N',
                                     rec_hosp_num=record['rec_hosp_num'])

        if id_rec <= 0:
            self.log.error(Logs.alert() + ' : RecordDetFromExt ERROR insertRecord')
            err = {"error": "insertRecord SQL error"}
            try:
                details = {"result": "ERROR", "reason": "INSERT_RECORD_FAILED"}
                Audit.insertAudit(audit_user, "RecordDetFromExt", "RECORD", None, "ERROR", details, "C")
            except Exception as err2:
                self.log.error(Logs.fileline() + ' : RecordDetFromExt ERROR audit insert record err=' + str(err2))
            return compose_ret(err, Constants.cst_content_type_json, 500)

        # insert in sigl_pj_sequence num_dos_jour
        pattern = num_dos_jour[:8] + "%04d"  # make pattern for table
        end_num = int(num_dos_jour[8:])      # get end number without 0
        ret = Record.insertPjSequence("numdosjour", pattern, end_num)

        if ret <= 0:
            self.log.error(Logs.alert() + ' : RecordDetFromExt ERROR insertPjSequence numdosjour')

        # insert in sigl_pj_sequence num_dos_an
        pattern = num_dos_an[:4] + "%06d"
        end_num = int(num_dos_an[4:])
        ret = Record.insertPjSequence("numdosan", pattern, end_num)

        if ret <= 0:
            self.log.error(Logs.alert() + ' : RecordDetFromExt ERROR insertPjSequence numdosan')

        # insert in sigl_pj_sequence num_dos_mois
        pattern = num_dos_mois[:6] + "%04d"
        end_num = int(num_dos_mois[6:])
        ret = Record.insertPjSequence("numdosmois", pattern, end_num)

        if ret <= 0:
            self.log.error(Logs.alert() + ' : RecordDetFromExt ERROR insertPjSequence numdosmois')

        # --- ANALYSIS ---
        l_ana       = args['ana_list']
        l_ana_code  = []
        l_id_act    = []
        l_samp      = args['samp_list']
        l_type_prel = []

        tot_price = 0

        for ana in l_ana:
            if ana.get('ana_code'):
                l_ana_code.append(ana['ana_code'])

        # make list of (ana_code,type_prel) from l_samp
        for samp in l_samp:
            # check if samp_ana in l_ana_code
            if samp['samp_ana'] in l_ana_code:
                if samp['samp_type'] == 'APF':
                    elem = (samp['samp_code'], 102)
                elif samp['samp_type'] == 'APFL':
                    elem = (samp['samp_code'], 35)
                elif samp['samp_type'] == 'BAL':
                    elem = (samp['samp_code'], 56)
                elif samp['samp_type'] == 'BIO':
                    elem = (samp['samp_code'], 38)
                elif samp['samp_type'] == 'BLD':
                    elem = (samp['samp_code'], 138)
                elif samp['samp_type'] == 'BPF':
                    elem = (samp['samp_code'], 100)
                elif samp['samp_type'] == 'CSF':
                    elem = (samp['samp_code'], 99)
                elif samp['samp_type'] == 'DW':
                    elem = (samp['samp_code'], 1014)
                elif samp['samp_type'] == 'GS':
                    elem = (samp['samp_code'], 1000)
                elif samp['samp_type'] == 'JPFL':
                    elem = (samp['samp_code'], 34)
                elif samp['samp_type'] == 'OTH':
                    elem = (samp['samp_code'], 163)
                elif samp['samp_type'] == 'PPF':
                    elem = (samp['samp_code'], 104)
                elif samp['samp_type'] == 'PS':
                    elem = (samp['samp_code'], 1189)
                elif samp['samp_type'] == 'SPUT':
                    elem = (samp['samp_code'], 50)
                elif samp['samp_type'] == 'STL':
                    elem = (samp['samp_code'], 141)
                elif samp['samp_type'] == 'SW':
                    elem = (samp['samp_code'], 1016)
                elif samp['samp_type'] == 'TS':
                    elem = (samp['samp_code'], 75)
                elif samp['samp_type'] == 'URN':
                    elem = (samp['samp_code'], 153)
                elif samp['samp_type'] == 'US':
                    elem = (samp['samp_code'], 152)
                elif samp['samp_type'] == 'VS':
                    elem = (samp['samp_code'], 162)
                elif samp['samp_type'] == 'WW':
                    elem = (samp['samp_code'], 1015)
                else:
                    self.log.error(Logs.alert() + ' : RecordDetFromExt ERROR samp_type does not match')
                    err = {"error": "samp_type does not match"}
                    try:
                        details = {"result": "ERROR", "reason": "SAMP_TYPE_MISMATCH", "id_rec": int(id_rec)}
                        Audit.insertAudit(audit_user, "RecordDetFromExt", "RECORD", int(id_rec), "ERROR", details, "C")
                    except Exception as err2:
                        self.log.error(Logs.fileline() + ' : RecordDetFromExt ERROR audit samp type mismatch err=' + str(err2))
                    return compose_ret(err, Constants.cst_content_type_json, 400)

                l_type_prel.append(elem)

        for ana in l_ana:
            # The analysis was resolved before the record was created
            tmp_ana = d_ana_found[ana['ana_code']]

            # calc price, an analysis with no rating counts as free
            ana_price = price_act * (tmp_ana['cote_valeur'] or 0)

            # No bill if internal record and hosp bill pref set to 0 (rec_type already turned into 184)
            if record['rec_type'] == 184 and not hosp_bill:
                ana_price = 0

            if ana['ana_emer'] == 'Y':
                ana['ana_emer'] = 4
            else:
                ana['ana_emer'] = 5

            if ana['ana_req'] == 'N':
                ana['ana_req'] = 5
            else:
                ana['ana_req'] = 4

            if ana['ana_out'] == 'Y':
                ana['ana_out'] = 4
            else:
                ana['ana_out'] = 5

            tot_price += ana_price

            id_req = Analysis.insertAnalysisReq(id_owner=0,
                                                id_dos=id_rec,
                                                ref_analyse=tmp_ana['id_data'],
                                                prix=ana_price,
                                                paye=5,  # not paid: the flag is never read back, billing works on the record total
                                                urgent=ana['ana_emer'],
                                                demande=ana['ana_req'],
                                                outsourced=ana['ana_out'])

            # Reference of this analysis in the calling system, so a later message naming it finds it again
            if ext_system and ana.get('ana_ref_ext') and id_req > 0:
                if External.insertRef(user=0, system=ext_system, ref=ana['ana_ref_ext'],
                                      object='ANALYSIS', id=id_req) <= 0:
                    self.log.error(Logs.alert() + ' : RecordDetFromExt ERROR insertRef analysis')

            if id_req <= 0:
                self.log.error(Logs.alert() + ' : RecordDetFromExt ERROR insertAnalysisReq')
                err = {"error": "insertAnalysisReq SQL error"}
                try:
                    details = {"result": "ERROR", "reason": "INSERT_ANALYSIS_REQ_FAILED", "id_rec": int(id_rec)}
                    Audit.insertAudit(audit_user, "RecordDetFromExt", "RECORD", int(id_rec), "ERROR", details, "C")
                except Exception as err2:
                    self.log.error(Logs.fileline() + ' : RecordDetFromExt ERROR audit insert analysis req err=' + str(err2))
                return compose_ret(err, Constants.cst_content_type_json, 500)

            # insert sampling act
            if tmp_ana['produit_biologique'] and tmp_ana['produit_biologique'] not in l_id_act:
                tmp_act = Analysis.getAnalysis(tmp_ana['produit_biologique'])

                if not tmp_act:
                    self.log.error(Logs.alert() + ' : RecordDetFromExt ERROR sampling act associated to analysis not found with code : ' + Logs.clean(ana['ana_code']))
                    err = {"error": "sampling act associated to analysis not found with code = " + str(ana['ana_code'])}
                    return compose_ret(err, Constants.cst_content_type_json, 404)

                # calc price of this act, an act with no rating counts as free
                ana_act_price = price_act * (tmp_act['cote_valeur'] or 0)

                # No bill if internal record and hosp bill pref set to 0 (rec_type already turned into 184)
                if record['rec_type'] == 184 and not hosp_bill:
                    ana_act_price = 0

                tot_price += ana_act_price

                id_act_req = Analysis.insertAnalysisReq(id_owner=0,
                                                        id_dos=id_rec,
                                                        ref_analyse=tmp_ana['produit_biologique'],
                                                        prix=ana_act_price,
                                                        paye=5,  # not paid: the flag is never read back, billing works on the record total
                                                        urgent=5,
                                                        demande=4,
                                                        outsourced='N')

                if id_act_req <= 0:
                    self.log.error(Logs.alert() + ' : RecordDetFromExt ERROR insertAnalysisReq')
                    err = {"error": "insertAnalysisReq for sampling act SQL error"}
                    try:
                        details = {"result": "ERROR", "reason": "INSERT_ANALYSIS_REQ_FAILED", "id_rec": int(id_rec)}
                        Audit.insertAudit(audit_user, "RecordDetFromExt", "RECORD", int(id_rec), "ERROR", details, "C")
                    except Exception as err2:
                        self.log.error(Logs.fileline() + ' : RecordDetFromExt ERROR audit insert analysis req err=' + str(err2))
                    return compose_ret(err, Constants.cst_content_type_json, 500)

                l_id_act.append(tmp_ana['produit_biologique'])

            # insert defaut sample associated to sampling act if not already required by received data
            elem = (ana['ana_code'], tmp_ana['type_prel'])

            if tmp_ana['type_prel'] and elem not in l_type_prel:
                id_samp = Product.insertProductReq(id_owner=0,
                                                   samp_date='',
                                                   type_prel=elem[1],
                                                   samp_id_ana=tmp_ana['id_data'],
                                                   statut=9,
                                                   id_dos=id_rec,
                                                   preleveur='',
                                                   samp_receipt_date='',
                                                   commentaire='',
                                                   lieu_prel=0,
                                                   lieu_prel_plus='',
                                                   localisation='',
                                                   code=elem[0])

                if id_samp <= 0:
                    self.log.error(Logs.alert() + ' : RecordDetFromExt ERROR insertProduct')
                    err = {"error": "insertProduct SQL error"}
                    try:
                        details = {"result": "ERROR", "reason": "INSERT_PRODUCT_FAILED", "id_rec": int(id_rec)}
                        Audit.insertAudit(audit_user, "RecordDetFromExt", "RECORD", int(id_rec), "ERROR", details, "C")
                    except Exception as err2:
                        self.log.error(Logs.fileline() + ' : RecordDetFromExt ERROR audit insert product err=' + str(err2))
                    return compose_ret(err, Constants.cst_content_type_json, 500)

        # --- SAMPLE ---
        for samp in l_samp:
            # check if samp_ana in l_ana_code
            if samp['samp_ana'] in l_ana_code:
                tmp_ana = Analysis.getAnalysisByCode(samp['samp_ana'])

                if samp['samp_type'] == 'APF':
                    samp['samp_type'] = 102
                elif samp['samp_type'] == 'APFL':
                    samp['samp_type'] = 35
                elif samp['samp_type'] == 'BAL':
                    samp['samp_type'] = 56
                elif samp['samp_type'] == 'BIO':
                    samp['samp_type'] = 38
                elif samp['samp_type'] == 'BLD':
                    samp['samp_type'] = 138
                elif samp['samp_type'] == 'BPF':
                    samp['samp_type'] = 100
                elif samp['samp_type'] == 'CSF':
                    samp['samp_type'] = 99
                elif samp['samp_type'] == 'DW':
                    samp['samp_type'] = 1014
                elif samp['samp_type'] == 'GS':
                    samp['samp_type'] = 1000
                elif samp['samp_type'] == 'JPFL':
                    samp['samp_type'] = 34
                elif samp['samp_type'] == 'OTH':
                    samp['samp_type'] = 163
                elif samp['samp_type'] == 'PPF':
                    samp['samp_type'] = 104
                elif samp['samp_type'] == 'PS':
                    samp['samp_type'] = 1189
                elif samp['samp_type'] == 'SPUT':
                    samp['samp_type'] = 50
                elif samp['samp_type'] == 'STL':
                    samp['samp_type'] = 141
                elif samp['samp_type'] == 'SW':
                    samp['samp_type'] = 1016
                elif samp['samp_type'] == 'TS':
                    samp['samp_type'] = 75
                elif samp['samp_type'] == 'URN':
                    samp['samp_type'] = 153
                elif samp['samp_type'] == 'US':
                    samp['samp_type'] = 152
                elif samp['samp_type'] == 'VS':
                    samp['samp_type'] = 162
                elif samp['samp_type'] == 'WW':
                    samp['samp_type'] = 1015
                else:
                    self.log.error(Logs.alert() + ' : RecordDetFromExt ERROR samp_type does not match')
                    err = {"error": "samp_type does not match"}
                    try:
                        details = {"result": "ERROR", "reason": "SAMP_TYPE_MISMATCH", "ana_code": str(ana.get('samp_ana')), "id_rec": int(id_rec)}
                        Audit.insertAudit(audit_user, "RecordDetFromExt", "RECORD", int(id_rec), "ERROR", details, "C")
                    except Exception as err2:
                        self.log.error(Logs.fileline() + ' : RecordDetFromExt ERROR audit sampling act not found err=' + str(err2))
                    return compose_ret(err, Constants.cst_content_type_json, 400)

                if samp['samp_status'] == 'D':
                    samp['samp_status'] = 8
                elif samp['samp_status'] == 'P':
                    samp['samp_status'] = 10
                else:
                    samp['samp_status'] = 9

                id_samp = Product.insertProductReq(id_owner=0,
                                                   samp_date=samp['samp_date'],
                                                   type_prel=samp['samp_type'],
                                                   samp_id_ana=tmp_ana['id_data'],
                                                   statut=samp['samp_status'],
                                                   id_dos=id_rec,
                                                   preleveur=samp['samp_name'],
                                                   samp_receipt_date=samp['samp_date_receipt'],
                                                   commentaire=samp['samp_comm'],
                                                   lieu_prel=0,
                                                   lieu_prel_plus='',
                                                   localisation='',
                                                   code=samp['samp_code'])

                if id_samp <= 0:
                    self.log.error(Logs.alert() + ' : RecordDetFromExt ERROR insertProduct')
                    err = {"error": "insertProduct SQL error"}
                    try:
                        details = {"result": "ERROR", "reason": "INSERT_PRODUCT_FAILED", "id_rec": int(id_rec)}
                        Audit.insertAudit(audit_user, "RecordDetFromExt", "RECORD", int(id_rec), "ERROR", details, "C")
                    except Exception as err2:
                        self.log.error(Logs.fileline() + ' : RecordDetFromExt ERROR audit insert product err=' + str(err2))
                    return compose_ret(err, Constants.cst_content_type_json, 500)

        # update prix, a_payer after insert analysis and calculate tot_remain
        tot_remain = Decimal(tot_price)

        if record['rec_percent_discount']:
            tot_remain = tot_remain * (1 - Decimal(record['rec_percent_discount']) / 100)

        if record['rec_insurance_cover']:
            tot_remain = tot_remain * (1 - Decimal(record['rec_insurance_cover']) / 100)

        ret = Record.updateRecordBill(id_rec, tot_price, tot_remain)

        if not ret:
            self.log.error(Logs.fileline() + ' : RecordDetFromExt updateRecordBill ERROR')
            err = {"error": "updateRecordBill SQL error"}
            try:
                details = {"result": "ERROR", "reason": "UPDATE_RECORD_BILL_FAILED", "id_rec": int(id_rec)}
                Audit.insertAudit(audit_user, "RecordDetFromExt", "RECORD", int(id_rec), "ERROR", details, "C")
            except Exception as err2:
                self.log.error(Logs.fileline() + ' : RecordDetFromExt ERROR audit update bill err=' + str(err2))
            return compose_ret(err, Constants.cst_content_type_json, 500)

        # --- RESULT AND VALIDATION ---
        type_validation = 250  # Administrative validation

        l_ana = Analysis.getAnalysisReq(id_rec, 'A')

        if not l_ana:
            self.log.error(Logs.fileline() + ' : ' + 'RecordDetFromExt ERROR l_ana empty')
            err = {"error": "getAnalysisReq SQL error for create result entry"}
            try:
                details = {"result": "ERROR", "reason": "GET_ANALYSIS_REQ_FAILED", "id_rec": int(id_rec)}
                Audit.insertAudit(audit_user, "RecordDetFromExt", "RECORD", int(id_rec), "ERROR", details, "C")
            except Exception as err2:
                self.log.error(Logs.fileline() + ' : RecordDetFromExt ERROR audit get analysis req err=' + str(err2))
            return compose_ret(err, Constants.cst_content_type_json, 500)

        # Loop on list_ana
        for ana in l_ana:
            l_ref = Analysis.getRefVariable(ana['ref_analyse'])

            for ref in l_ref:
                if ref and ref['id_refvariable']:
                    ret = Result.insertResult(id_owner=0,
                                              id_analyse=ana['id_data'],
                                              ref_variable=ref['id_refvariable'],
                                              obligatoire=ref['obligatoire'])

                    if ret <= 0:
                        self.log.error(Logs.alert() + ' : RecordDetFromExt ERROR  insert result')
                        err = {"error": "insertResult SQL error"}
                        try:
                            details = {"result": "ERROR", "reason": "INSERT_RESULT_FAILED", "id_rec": int(id_rec)}
                            Audit.insertAudit(audit_user, "RecordDetFromExt", "RECORD", int(id_rec), "ERROR", details, "C")
                        except Exception as err2:
                            self.log.error(Logs.fileline() + ' : RecordDetFromExt ERROR audit insert result err=' + str(err2))
                        return compose_ret(err, Constants.cst_content_type_json, 500)

                    res = {}
                    res['id_res'] = ret

                    # insert corresponding validation
                    ret = Result.insertValidation(id_owner=0,
                                                  id_resultat=res['id_res'],
                                                  date_validation=datetime.strftime(datetime.now(), "%Y-%m-%d %H:%M:%S"),
                                                  utilisateur=0,
                                                  valeur=None,
                                                  type_validation=type_validation,
                                                  commentaire=None,
                                                  motif_annulation=None)

                    if ret <= 0:
                        self.log.error(Logs.alert() + ' : RecordDetFromExt ERROR  insert validation')
                        err = {"error": "insertValidation SQL error"}
                        try:
                            details = {"result": "ERROR", "reason": "INSERT_VALIDATION_FAILED", "id_rec": int(id_rec)}
                            Audit.insertAudit(audit_user, "RecordDetFromExt", "RECORD", int(id_rec), "ERROR", details, "C")
                        except Exception as err2:
                            self.log.error(Logs.fileline() + ' : RecordDetFromExt ERROR audit insert validation err=' + str(err2))
                        return compose_ret(err, Constants.cst_content_type_json, 500)

        # update status of record an date of validation
        ret = Record.updateRecordStat(id_rec, 182)

        if not ret:
            self.log.error(Logs.fileline() + ' : RecordDetFromExt ERROR RecordStat update')
            err = {"error": "updateRecordStat SQL error"}
            try:
                details = {"result": "ERROR", "reason": "UPDATE_RECORD_STAT_FAILED", "id_rec": int(id_rec)}
                Audit.insertAudit(audit_user, "RecordDetFromExt", "RECORD", int(id_rec), "ERROR", details, "U")
            except Exception as err2:
                self.log.error(Logs.fileline() + ' : RecordDetFromExt ERROR audit update stat err=' + str(err2))
            return compose_ret(err, Constants.cst_content_type_json, 500)

        # Link the external references to the new record and to its patient
        if ext_system and ext_ref:
            if External.insertRef(user=0, system=ext_system, ref=ext_ref, object='RECORD', id=id_rec) <= 0:
                self.log.error(Logs.alert() + ' : RecordDetFromExt ERROR insertRef record')

        if ext_system and ext_pat_ref and id_pat_ext <= 0:
            if External.insertRef(user=0, system=ext_system, ref=ext_pat_ref, object='PATIENT', id=id_pat) <= 0:
                self.log.error(Logs.alert() + ' : RecordDetFromExt ERROR insertRef patient')

        # Reference of the patient resource itself, the only one a FHIR link can name
        if ext_system and ext_pat_res:
            if External.getIdByRef(ext_system, 'PATIENT_RESOURCE', ext_pat_res) <= 0:
                if External.insertRef(user=0, system=ext_system, ref=ext_pat_res,
                                      object='PATIENT_RESOURCE', id=id_pat) <= 0:
                    self.log.error(Logs.alert() + ' : RecordDetFromExt ERROR insertRef patient resource')

        self.log.info(Logs.fileline() + ' : TRACE RecordDetFromExt')
        try:
            details = {"result": "SUCCESS", "id_rec": int(id_rec),
                       "num_dos_jour": num_dos_jour, "num_dos_mois": num_dos_mois, "num_dos_an": num_dos_an}
            Audit.insertAudit(audit_user, "RecordDetFromExt", "RECORD", int(id_rec), "SUCCESS", details, "C")
        except Exception as err2:
            self.log.error(Logs.fileline() + ' : RecordDetFromExt ERROR audit success err=' + str(err2))
        return compose_ret(id_rec, Constants.cst_content_type_json, 200)


class RecordListUpdatedFromExt(Resource):
    log = logging.getLogger('log_services')

    # A record is read again at every status change, so one call brings back few of them
    cst_limit = 500

    @require_oauth('external/record')
    def post(self):
        """
        List the records of an outside system changed since a date, for third-party applications
        (scope external/record). Only the records carrying an external reference are listed, oldest
        change first, 500 at most.

        Body:
            date_from (str): date of the last call, format YYYY-MM-DD HH:MM:SS, required.
            system (str, optional): short name of the outside system, every one of them when absent.

        Returns:
            200: list of records, same fields as the read of one record, analyses left out.
            400: date_from missing or malformed.
        """
        audit_user = request.oauth_user
        args = request.get_json() or {}

        self.log.info(Logs.fileline() + ' : RecordListUpdatedFromExt API access authorized')

        if 'date_from' not in args or not args['date_from']:
            self.log.error(Logs.fileline() + ' : RecordListUpdatedFromExt ERROR date_from missing')
            err = {"error": "missing date_from"}
            return compose_ret(err, Constants.cst_content_type_json, 400)

        try:
            datetime.strptime(args['date_from'], Constants.cst_dt_HMS)
        except ValueError:
            self.log.error(Logs.fileline() + ' : RecordListUpdatedFromExt ERROR date_from malformed')
            err = {"error": "date_from must be formatted YYYY-MM-DD HH:MM:SS"}
            return compose_ret(err, Constants.cst_content_type_json, 400)

        system = args.get('system', '')

        l_res   = []
        d_index = {}

        for record in Record.getRecordListForExchange(args['date_from'], system, self.cst_limit):
            block = record_for_exchange(record)
            block["ana_list"] = []

            d_index[record['id_data']] = block
            l_res.append(block)

        # Analyses of every listed record read in one go, rather than one call per record
        if d_index:
            for ana in Record.getReqAnalysisListForExchange(list(d_index)):
                d_index[ana['id_rec']]["ana_list"].append(analysis_for_exchange(ana))

        self.log.info(Logs.fileline() + ' : RecordListUpdatedFromExt count=' + str(len(l_res)))
        try:
            details = {"result": "SUCCESS", "action": "VIEW", "date_from": str(args['date_from']),
                       "system": str(system), "count": len(l_res)}
            Audit.insertAudit(audit_user, "RecordListUpdatedFromExt", "RECORD", None, "SUCCESS", details, "R")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : RecordListUpdatedFromExt ERROR audit success err=' + str(err))
        return compose_ret(l_res, Constants.cst_content_type_json, 200)


class RecordAnaRefFromExt(Resource):
    log = logging.getLogger('log_services')

    @require_oauth('external/record')
    def get(self, system, ref):
        """
        Read the record holding one requested analysis, named by the reference the calling system
        gave at creation (scope external/record). A calling system that only keeps its own
        reference needs this to learn the number the laboratory gave to the request.

        Args:
            system (str): short name of the calling system.
            ref (str): reference of the analysis in that system.

        Returns:
            200: the record as the read of a record returns it, plus analysis with the one asked.
            404: no analysis of this system carries this reference, or it is no longer in a record.
        """
        audit_user = request.oauth_user

        self.log.info(Logs.fileline() + ' : RecordAnaRefFromExt API access authorized')

        id_req = External.getIdByRef(system, 'ANALYSIS', ref)

        if id_req <= 0:
            self.log.error(Logs.alert() + ' : RecordAnaRefFromExt ERROR reference not found : ' +
                           Logs.clean(str(ref)))
            err = {"error": "analysis not found with reference = " + str(ref)}
            return compose_ret(err, Constants.cst_content_type_json, 404)

        ana = Analysis.getAnalysisReqForExchange(id_req)

        if not ana:
            self.log.error(Logs.fileline() + ' : RecordAnaRefFromExt ERROR analysis gone id_req=' + str(id_req))
            err = {"error": "analysis no longer in a record"}
            return compose_ret(err, Constants.cst_content_type_json, 404)

        record = Record.getRecordForExchange(ana['id_rec'])

        if not record:
            self.log.error(Logs.fileline() + ' : RecordAnaRefFromExt ERROR record not found id_rec=' +
                           str(ana['id_rec']))
            err = {"error": "record not found"}
            return compose_ret(err, Constants.cst_content_type_json, 404)

        l_res = record_for_exchange(record)

        # Only the analysis that carries this reference, the caller asked for that one
        for row in Record.getReqAnalysisForExchange(ana['id_rec']):
            if row['id_req'] == id_req:
                l_res['analysis'] = analysis_for_exchange(row)
                break

        try:
            details = {"result": "OK", "system": str(system), "ref": str(ref), "id_req": int(id_req)}
            Audit.insertAudit(audit_user, "RecordAnaRefFromExt", "RECORD", int(ana['id_rec']), "OK", details, "R")
        except Exception as err2:
            self.log.error(Logs.fileline() + ' : RecordAnaRefFromExt ERROR audit err=' + str(err2))

        return compose_ret(l_res, Constants.cst_content_type_json)


class RecordAnaCancelFromExt(Resource):
    log = logging.getLogger('log_services')

    @require_oauth('external/record')
    def post(self):
        """
        Cancel one analysis of a record on behalf of the system that asked for it (scope
        external/record). The analysis is named by the reference that system gave at creation.
        It is removed as the laboratory would remove it, bill included, and the record itself
        goes to sigl_02_deleted when its last analysis leaves.

        Body:
            system (str): short name of the calling system, required.
            analysis (str): reference of the analysis in that system, required.

        Returns:
            200: id_rec, ana_code, and record_deleted saying whether the record went away with it.
            400: system or analysis missing.
            404: no analysis of this system carries this reference.
            409: a result already carries a value, the analysis was run and stays billed.
            500: bill update or deletion failed.
        """
        audit_user = request.oauth_user
        args = request.get_json() or {}

        self.log.info(Logs.fileline() + ' : RecordAnaCancelFromExt API access authorized')

        if 'system' not in args or not args['system'] or 'analysis' not in args or not args['analysis']:
            self.log.error(Logs.fileline() + ' : RecordAnaCancelFromExt ERROR args missing')
            err = {"error": "missing system or analysis"}
            return compose_ret(err, Constants.cst_content_type_json, 400)

        id_req = External.getIdByRef(args['system'], 'ANALYSIS', args['analysis'])

        if id_req <= 0:
            self.log.error(Logs.alert() + ' : RecordAnaCancelFromExt ERROR reference not found : ' +
                           Logs.clean(str(args['analysis'])))
            err = {"error": "analysis not found with reference = " + str(args['analysis'])}
            try:
                details = {"result": "ERROR", "reason": "REFERENCE_NOT_FOUND",
                           "system": str(args['system']), "ref": str(args['analysis'])}
                Audit.insertAudit(audit_user, "RecordAnaCancelFromExt", "RECORD", None, "ERROR", details, "D")
            except Exception as err2:
                self.log.error(Logs.fileline() + ' : RecordAnaCancelFromExt ERROR audit not found err=' + str(err2))
            return compose_ret(err, Constants.cst_content_type_json, 404)

        ana = Analysis.getAnalysisReqForExchange(id_req)

        if not ana:
            self.log.error(Logs.alert() + ' : RecordAnaCancelFromExt ERROR analysis already gone id_req=' + str(id_req))
            err = {"error": "analysis no longer in a record"}
            return compose_ret(err, Constants.cst_content_type_json, 404)

        # A result with a value means the analysis was run, so it is neither removed nor unbilled
        if ana['nb_value'] > 0:
            self.log.error(Logs.fileline() + ' : RecordAnaCancelFromExt ERROR result already entered id_req=' +
                           str(id_req))
            err = {"error": "a result is already entered for this analysis"}
            try:
                details = {"result": "ERROR", "reason": "RESULT_ALREADY_ENTERED", "id_req": int(id_req),
                           "id_rec": int(ana['id_rec']), "system": str(args['system'])}
                Audit.insertAudit(audit_user, "RecordAnaCancelFromExt", "RECORD", int(ana['id_rec']),
                                  "ERROR", details, "D")
            except Exception as err2:
                self.log.error(Logs.fileline() + ' : RecordAnaCancelFromExt ERROR audit result err=' + str(err2))
            return compose_ret(err, Constants.cst_content_type_json, 409)

        id_rec = ana['id_rec']

        # Bill of the record first, as the laboratory screen does
        if ana['price'] and ana['price'] > 0:
            if not Record.removeRecordBill(id_rec, ana['price']):
                self.log.error(Logs.alert() + ' : RecordAnaCancelFromExt ERROR removeRecordBill')
                err = {"error": "removeRecordBill SQL error"}
                return compose_ret(err, Constants.cst_content_type_json, 500)

        if not Analysis.deleteAnalysisReq(id_req, id_rec, ana['id_ana'], ''):
            self.log.error(Logs.alert() + ' : RecordAnaCancelFromExt ERROR deleteAnalysisReq')
            err = {"error": "deleteAnalysisReq SQL error"}
            return compose_ret(err, Constants.cst_content_type_json, 500)

        # The empty results of this analysis leave with it
        for res in Result.getResultOfAnalysis(id_req):
            Result.deleteResult(res['id_res'])

        deleted = False

        # Nothing left to do in the laboratory, the record joins the deleted ones
        if Analysis.countAnalysisOfRecord(id_rec) == 0:
            if not Analysis.deleteAnalysisByRecord(id_rec) or not Record.deleteRecord(id_rec):
                self.log.error(Logs.alert() + ' : RecordAnaCancelFromExt ERROR deleteRecord id_rec=' + str(id_rec))
                err = {"error": "deleteRecord SQL error"}
                return compose_ret(err, Constants.cst_content_type_json, 500)

            deleted = True

        l_res = {"id_rec": id_rec, "ana_code": ana['ana_code'], "record_deleted": 'Y' if deleted else 'N'}

        self.log.info(Logs.fileline() + ' : RecordAnaCancelFromExt id_req=' + str(id_req) +
                      ' id_rec=' + str(id_rec) + ' record_deleted=' + str(deleted))
        try:
            details = {"result": "SUCCESS", "id_req": int(id_req), "id_rec": int(id_rec),
                       "ana_code": str(ana['ana_code']), "system": str(args['system']),
                       "ref": str(args['analysis']), "record_deleted": 'Y' if deleted else 'N'}
            Audit.insertAudit(audit_user, "RecordAnaCancelFromExt", "RECORD", int(id_rec), "SUCCESS", details, "D")
        except Exception as err2:
            self.log.error(Logs.fileline() + ' : RecordAnaCancelFromExt ERROR audit success err=' + str(err2))
        return compose_ret(l_res, Constants.cst_content_type_json, 200)


class RecordComm(Resource):
    log = logging.getLogger('log_services')

    @require_oauth()
    def post(self, id_rec):
        """
        Update the comment of a record.

        Args:
            id_rec (int): record id.

        Body:
            comm (str): new comment.

        Returns:
            200: empty body.
            400: comm missing.
            500: update failed.
        """
        audit_user = request.oauth_user

        # Record comment from the administrative record
        if not User.hasRight(audit_user, 'RECORD_18'):
            self.log.error(Logs.fileline() + ' : RecordComm ERROR forbidden')
            return compose_ret('', Constants.cst_content_type_json, 403)
        args = request.get_json()

        if 'comm' not in args:
            self.log.error(Logs.fileline() + ' : RecordComm ERROR args missing')
            try:
                details = {"result": "ERROR", "reason": "ARGS_MISSING", "missing": ["comm"], "id_rec": int(id_rec)}
                Audit.insertAudit(audit_user, "RecordComm", "RECORD", int(id_rec), "ERROR", details, "U")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : RecordComm ERROR audit args missing err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 400)

        ret = Record.updateRecordComm(id_rec, args['comm'])

        if not ret:
            self.log.error(Logs.fileline() + ' : ERROR RecordComm update')
            try:
                details = {"result": "ERROR", "reason": "UPDATE_RECORD_COMM_FAILED", "id_rec": int(id_rec)}
                Audit.insertAudit(audit_user, "RecordComm", "RECORD", int(id_rec), "ERROR", details, "U")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : RecordComm ERROR audit update err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 500)

        self.log.info(Logs.fileline() + ' : TRACE RecordComm')
        try:
            details = {"result": "SUCCESS", "id_rec": int(id_rec)}
            Audit.insertAudit(audit_user, "RecordComm", "RECORD", int(id_rec), "SUCCESS", details, "U")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : RecordComm ERROR audit success err=' + str(err))
        return compose_ret('', Constants.cst_content_type_json)


class RecordLast(Resource):
    log = logging.getLogger('log_services')

    @require_oauth()
    def get(self):
        """
        Return the last record created.

        Returns:
            200: record fields, dates formatted, amounts as floats.
            404: no record.
        """
        audit_user = request.oauth_user

        # Laboratory screen: a prescriber never reads it
        if User.getCallerPrescriber(audit_user) is not None:
            self.log.error(Logs.fileline() + ' : RecordLast ERROR forbidden to a prescriber')
            return compose_ret('', Constants.cst_content_type_json, 403)
        record = Record.getLastRecord()

        if not record:
            self.log.error(Logs.fileline() + ' : ' + 'RecordLast ERROR not found')
            try:
                details = {"result": "ERROR", "reason": "NOT_FOUND"}
                Audit.insertAudit(audit_user, "RecordLast", "RECORD", None, "ERROR", details, "R")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : RecordLast ERROR audit not found err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 404)

        # Replace None by empty string
        for key, value in list(record.items()):
            if record[key] is None:
                record[key] = ''

        if record['rec_date_receipt']:
            record['rec_date_receipt'] = datetime.strftime(record['rec_date_receipt'], Constants.cst_dt_HM)

        if record['date_prescription']:
            record['date_prescription'] = datetime.strftime(record['date_prescription'], Constants.cst_isodate)

        if record['rec_parcel_date']:
            record['rec_parcel_date'] = datetime.strftime(record['rec_parcel_date'], Constants.cst_dt_HM)

        if record['rec_date_save']:
            record['rec_date_save'] = datetime.strftime(record['rec_date_save'], Constants.cst_dt_HM)

        if record['date_hosp']:
            record['date_hosp'] = datetime.strftime(record['date_hosp'], Constants.cst_isodate)

        # decimal number not serializable in JSON, convert except if empty string
        if record['prix']:
            record['prix'] = float(record['prix'])
        else:
            record['prix'] = 0

        if record['remise_pourcent']:
            record['remise_pourcent'] = float(record['remise_pourcent'])
        else:
            record['remise_pourcent'] = 0

        if record['assu_pourcent']:
            record['assu_pourcent'] = float(record['assu_pourcent'])
        else:
            record['assu_pourcent'] = 0

        if record['a_payer']:
            record['a_payer'] = float(record['a_payer'])
        else:
            record['a_payer'] = 0

        self.log.info(Logs.fileline() + ' : RecordLast')
        try:
            id_rec = record.get("id_rec")
            details = {"result": "SUCCESS", "id_rec": int(id_rec) if id_rec else None}
            Audit.insertAudit(audit_user, "RecordLast", "RECORD", int(id_rec) if id_rec else None, "SUCCESS", details, "R")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : RecordLast ERROR audit success err=' + str(err))
        return compose_ret(record, Constants.cst_content_type_json, 200)


class RecordNext(Resource):
    log = logging.getLogger('log_services')

    @require_oauth()
    def get(self, id_rec):
        """
        Return the next record waiting for biological validation after a given one.

        Args:
            id_rec (int): current record id.

        Returns:
            200: id of the next record, 0 when none.
        """
        audit_user = request.oauth_user

        # Laboratory screen: a prescriber never reads it
        if User.getCallerPrescriber(audit_user) is not None:
            self.log.error(Logs.fileline() + ' : RecordNext ERROR forbidden to a prescriber')
            return compose_ret('', Constants.cst_content_type_json, 403)
        id_rec_next = 0

        rec = Record.getRecordNext(id_rec)

        if not rec:
            self.log.error(Logs.fileline() + ' : TRACE RecordNext not found')
        else:
            id_rec_next = rec['id_data']

        self.log.info(Logs.fileline() + ' : TRACE RecordNext')
        try:
            details = {"result": "SUCCESS", "id_rec": int(id_rec)}
            Audit.insertAudit(audit_user, "RecordNext", "RECORD", int(id_rec), "SUCCESS", details, "R")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : RecordNext ERROR audit success err=' + str(err))
        return compose_ret(id_rec_next, Constants.cst_content_type_json)


class RecordStat(Resource):
    log = logging.getLogger('log_services')

    @require_oauth()
    def post(self, id_rec):
        """
        Change the status of a record.

        Args:
            id_rec (int): record id.

        Body:
            stat (int): new status.

        Returns:
            200: empty body.
            400: stat missing.
            500: update failed.
        """
        audit_user = request.oauth_user

        # Record status set from a new request or after added analyses
        if not User.hasRight(audit_user, 'RECORD_11', 'RECORD_12', 'RECORD_17'):
            self.log.error(Logs.fileline() + ' : RecordStat ERROR forbidden')
            return compose_ret('', Constants.cst_content_type_json, 403)
        args = request.get_json()

        if 'stat' not in args:
            self.log.error(Logs.fileline() + ' : RecordStat ERROR args missing')
            try:
                details = {"result": "ERROR", "reason": "ARGS_MISSING", "missing": ["stat"], "id_rec": int(id_rec)}
                Audit.insertAudit(audit_user, "RecordStat", "RECORD", int(id_rec), "ERROR", details, "U")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : RecordStat ERROR audit args missing err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 400)

        ret = Record.updateRecordStat(id_rec, args['stat'])

        if not ret:
            self.log.error(Logs.fileline() + ' : ERROR RecordStat update')
            try:
                details = {"result": "ERROR", "reason": "UPDATE_RECORD_STAT_FAILED", "id_rec": int(id_rec)}
                Audit.insertAudit(audit_user, "RecordStat", "RECORD", int(id_rec), "ERROR", details, "U")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : RecordStat ERROR audit update err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 500)

        self.log.info(Logs.fileline() + ' : TRACE RecordStat')
        try:
            details = {"result": "SUCCESS", "id_rec": int(id_rec), "stat": args.get("stat")}
            Audit.insertAudit(audit_user, "RecordStat", "RECORD", int(id_rec), "SUCCESS", details, "U")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : RecordStat ERROR audit success err=' + str(err))
        return compose_ret('', Constants.cst_content_type_json)


class RecordListAna(Resource):
    log = logging.getLogger('log_services')

    @require_oauth()
    def get(self, id_rec):
        """
        Return the analyses requested in a record.

        Args:
            id_rec (int): record id.

        Returns:
            200: list of analyses, name translated.
            404: no analysis in this record.
        """
        audit_user = request.oauth_user

        # A prescriber only reads his own records
        id_pres = User.getCallerPrescriber(audit_user)
        if id_pres is not None and not Record.isRecordOfPrescriber(id_rec, id_pres):
            self.log.error(Logs.fileline() + ' : RecordListAna ERROR record of another prescriber id_rec=' + str(id_rec))
            return compose_ret('', Constants.cst_content_type_json, 403)
        l_datas = Record.getRecordListAnalysis(id_rec)

        if not l_datas:
            self.log.error(Logs.fileline() + ' : ' + 'RecordListAna ERROR not found')
            try:
                details = {"result": "ERROR", "reason": "NOT_FOUND", "id_rec": int(id_rec)}
                Audit.insertAudit(audit_user, "RecordListAna", "RECORD", int(id_rec), "ERROR", details, "R")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : RecordListAna ERROR audit not found err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 404)

        Various.useLangDB()

        for data in l_datas:
            # Replace None by empty string
            for key, value in list(data.items()):
                if data[key] is None:
                    data[key] = ''
                elif key == 'name' and data[key]:
                    data[key] = _(data[key].strip())

        self.log.info(Logs.fileline() + ' : RecordListAna id_rec=' + str(id_rec))
        try:
            details = {"result": "SUCCESS", "id_rec": int(id_rec), "count": len(l_datas) if l_datas else 0}
            Audit.insertAudit(audit_user, "RecordListAna", "RECORD", int(id_rec), "SUCCESS", details, "R")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : RecordListAna ERROR audit success err=' + str(err))
        return compose_ret(l_datas, Constants.cst_content_type_json, 200)


class RecordNbEmer(Resource):
    log = logging.getLogger('log_services')

    @require_oauth()
    def post(self):
        """
        Return the number of emergency records.

        Body (optional):
            link_fam (list): family ids to filter by.

        Returns:
            200: count as a raw scalar.
        """
        audit_user = request.oauth_user

        # Laboratory screen: a prescriber never reads it
        if User.getCallerPrescriber(audit_user) is not None:
            self.log.error(Logs.fileline() + ' : RecordNbEmer ERROR forbidden to a prescriber')
            return compose_ret('', Constants.cst_content_type_json, 403)
        args = request.get_json()

        if not args:
            args = {}

        res = Record.getRecordNbEmer(args)

        if not res:
            self.log.error(Logs.fileline() + ' : TRACE RecordNbEmer not found')
            nb_emer = 0
        else:
            nb_emer = res['nb_emer']

        self.log.info(Logs.fileline() + ' : TRACE RecordNbEmer')
        try:
            details = {"result": "SUCCESS", "nb_emer": int(nb_emer)}
            Audit.insertAudit(audit_user, "RecordNbEmer", "RECORD", None, "SUCCESS", details, "R")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : RecordNbEmer ERROR audit success err=' + str(err))
        return compose_ret(nb_emer, Constants.cst_content_type_json)


class RecordNbRecTech(Resource):
    log = logging.getLogger('log_services')

    @require_oauth()
    def get(self):
        """
        Return the number of records waiting for technical validation.

        Returns:
            200: count as a raw scalar.
        """
        audit_user = request.oauth_user

        # Laboratory screen: a prescriber never reads it
        if User.getCallerPrescriber(audit_user) is not None:
            self.log.error(Logs.fileline() + ' : RecordNbRecTech ERROR forbidden to a prescriber')
            return compose_ret('', Constants.cst_content_type_json, 403)
        res = Record.getRecordNbRecTech()

        if not res:
            self.log.error(Logs.fileline() + ' : TRACE RecordNbRecTech not found')
            nb_rec_tech = 0
        else:
            nb_rec_tech = res['nb_rec_tech']

        self.log.info(Logs.fileline() + ' : TRACE RecordNbRecTech')
        try:
            details = {"result": "SUCCESS", "nb_rec_tech": int(nb_rec_tech)}
            Audit.insertAudit(audit_user, "RecordNbRecTech", "RECORD", None, "SUCCESS", details, "R")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : RecordNbRecTech ERROR audit success err=' + str(err))
        return compose_ret(nb_rec_tech, Constants.cst_content_type_json)


class RecordNbRecBio(Resource):
    log = logging.getLogger('log_services')

    @require_oauth()
    def get(self):
        """
        Return the number of records waiting for biological validation.

        Returns:
            200: count as a raw scalar.
        """
        audit_user = request.oauth_user

        # Laboratory screen: a prescriber never reads it
        if User.getCallerPrescriber(audit_user) is not None:
            self.log.error(Logs.fileline() + ' : RecordNbRecBio ERROR forbidden to a prescriber')
            return compose_ret('', Constants.cst_content_type_json, 403)
        res = Record.getRecordNbRecBio()

        if not res:
            self.log.error(Logs.fileline() + ' : TRACE RecordNbRecBio not found')
            nb_rec_bio = 0
        else:
            nb_rec_bio = res['nb_rec_bio']

        self.log.info(Logs.fileline() + ' : TRACE RecordNbRecBio')
        try:
            details = {"result": "SUCCESS", "nb_rec_bio": int(nb_rec_bio)}
            Audit.insertAudit(audit_user, "RecordNbRecBio", "RECORD", None, "SUCCESS", details, "R")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : RecordNbRecBio ERROR audit success err=' + str(err))
        return compose_ret(nb_rec_bio, Constants.cst_content_type_json)


class RecordNbRec(Resource):
    log = logging.getLogger('log_services')

    @require_oauth()
    def get(self):
        """
        Return the number of records.

        Returns:
            200: count as a raw scalar.
        """
        audit_user = request.oauth_user

        # Laboratory screen: a prescriber never reads it
        if User.getCallerPrescriber(audit_user) is not None:
            self.log.error(Logs.fileline() + ' : RecordNbRec ERROR forbidden to a prescriber')
            return compose_ret('', Constants.cst_content_type_json, 403)
        res = Record.getRecordNbRec()

        if not res:
            self.log.error(Logs.fileline() + ' : TRACE RecordNbRec not found')
            nb_rec = 0
        else:
            nb_rec = res['nb_rec']

        self.log.info(Logs.fileline() + ' : TRACE RecordNbRec')
        try:
            details = {"result": "SUCCESS", "nb_rec": int(nb_rec)}
            Audit.insertAudit(audit_user, "RecordNbRec", "RECORD", None, "SUCCESS", details, "R")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : RecordNbRec ERROR audit success err=' + str(err))
        return compose_ret(nb_rec, Constants.cst_content_type_json)


class RecordNbRecToday(Resource):
    log = logging.getLogger('log_services')

    @require_oauth()
    def get(self):
        """
        Return the number of records numbered today and already biologically validated.

        Returns:
            200: count as a raw scalar.
        """
        audit_user = request.oauth_user

        # Laboratory screen: a prescriber never reads it
        if User.getCallerPrescriber(audit_user) is not None:
            self.log.error(Logs.fileline() + ' : RecordNbRecToday ERROR forbidden to a prescriber')
            return compose_ret('', Constants.cst_content_type_json, 403)
        num_today = datetime.now().strftime("%Y%m%d")

        res = Record.getRecordNbRecToday(num_today)

        if not res:
            self.log.error(Logs.fileline() + ' : TRACE RecordNbRecToday not found')
            nb_rec_today = 0
        else:
            nb_rec_today = res['nb_rec_today']

        self.log.info(Logs.fileline() + ' : TRACE RecordNbRecToday')
        try:
            details = {"result": "SUCCESS", "nb_rec_today": int(nb_rec_today)}
            Audit.insertAudit(audit_user, "RecordNbRecToday", "RECORD", None, "SUCCESS", details, "R")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : RecordNbRecToday ERROR audit success err=' + str(err))
        return compose_ret(nb_rec_today, Constants.cst_content_type_json)


class RecordValid(Resource):
    log = logging.getLogger('log_services')

    @require_oauth()
    def get(self, id_rec):
        """
        Return the validation entry of a record.

        Args:
            id_rec (int): record id.

        Returns:
            200: validation fields, date as YYYY-MM-DD HH:MM.
            404: no validation entry.
        """
        audit_user = request.oauth_user

        # Laboratory screen: a prescriber never reads it
        if User.getCallerPrescriber(audit_user) is not None:
            self.log.error(Logs.fileline() + ' : RecordValid ERROR forbidden to a prescriber')
            return compose_ret('', Constants.cst_content_type_json, 403)
        rev = Record.getRecordValidation(id_rec)

        if not rev:
            self.log.error(Logs.fileline() + ' : TRACE RecordValid not found')
            try:
                details = {"result": "ERROR", "reason": "NOT_FOUND", "id_rec": int(id_rec)}
                Audit.insertAudit(audit_user, "RecordValid", "RECORD", int(id_rec), "ERROR", details, "R")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : RecordValid ERROR audit not found err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 404)

        if rev['rev_date']:
            rev['rev_date'] = datetime.strftime(rev['rev_date'], Constants.cst_dt_HM)

        self.log.info(Logs.fileline() + ' : TRACE RecordValid')
        try:
            details = {"result": "SUCCESS", "id_rec": int(id_rec)}
            Audit.insertAudit(audit_user, "RecordValid", "RECORD", int(id_rec), "SUCCESS", details, "R")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : RecordValid ERROR audit success err=' + str(err))
        return compose_ret(rev, Constants.cst_content_type_json)

    @require_oauth()
    def post(self, id_rec):
        """
        Add a validation entry to a record.

        Args:
            id_rec (int): record id.

        Body:
            id_user (int): user validating.
            comm (str): comment.

        Returns:
            200: empty body.
            400: id_user or comm missing.
            500: insertion failed.
        """
        audit_user = request.oauth_user

        # Record validation from the biological validation screen
        if not User.hasRight(audit_user, 'RECORD_6'):
            self.log.error(Logs.fileline() + ' : RecordValid ERROR forbidden')
            return compose_ret('', Constants.cst_content_type_json, 403)
        args = request.get_json()

        if 'id_user' not in args or 'comm' not in args:
            self.log.error(Logs.fileline() + ' : ERROR RecordValid args missing')
            try:
                details = {"result": "ERROR", "reason": "ARGS_MISSING", "missing": ["id_user", "comm"], "id_rec": int(id_rec)}
                Audit.insertAudit(audit_user, "RecordValid", "RECORD", int(id_rec), "ERROR", details, "U")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : RecordValid ERROR audit args missing err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 400)

        ret = Record.insertRecordValidation(id_user=args['id_user'], id_rec=id_rec, comm=args['comm'])

        if not ret:
            self.log.error(Logs.fileline() + ' : ERROR RecordValid insert')
            try:
                details = {"result": "ERROR", "reason": "INSERT_RECORD_VALIDATION_FAILED", "id_rec": int(id_rec),
                           "id_user": args.get("id_user")}
                Audit.insertAudit(audit_user, "RecordValid", "RECORD", int(id_rec), "ERROR", details, "U")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : RecordValid ERROR audit insert err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 500)

        self.log.info(Logs.fileline() + ' : TRACE RecordValid')
        try:
            details = {"result": "SUCCESS", "id_rec": int(id_rec), "id_user": args.get("id_user")}
            Audit.insertAudit(audit_user, "RecordValid", "RECORD", int(id_rec), "SUCCESS", details, "U")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : RecordValid ERROR audit success err=' + str(err))
        return compose_ret('', Constants.cst_content_type_json)


class RecordNumInt(Resource):
    log = logging.getLogger('log_services')

    @require_oauth()
    def get(self, rec_num_int):
        """
        Check whether an internal record number is already used.

        Args:
            rec_num_int (str): internal record number.

        Returns:
            200: 1 if the number exists, 0 otherwise.
            500: -1 on SQL error.
        """
        audit_user = request.oauth_user
        ret = Record.rec_num_int_exist(rec_num_int)

        if ret and ret == -1:
            self.log.error(Logs.fileline() + ' : ' + 'RecordNumInt ERROR sql')
            try:
                details = {"result": "ERROR", "reason": "SQL_ERROR", "rec_num_int": str(rec_num_int)}
                Audit.insertAudit(audit_user, "RecordNumInt", "RECORD", None, "ERROR", details, "R")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : RecordNumInt ERROR audit sql err=' + str(err))
            return compose_ret(-1, Constants.cst_content_type_json, 500)

        if ret:
            self.log.info(Logs.fileline() + ' : ' + 'RecordNumInt WARNING code already exist')
            try:
                details = {"result": "SUCCESS", "rec_num_int": str(rec_num_int), "exists": "Y"}
                Audit.insertAudit(audit_user, "RecordNumInt", "RECORD", None, "SUCCESS", details, "R")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : RecordNumInt ERROR audit exists err=' + str(err))
            return compose_ret(1, Constants.cst_content_type_json, 200)
        else:
            self.log.info(Logs.fileline() + ' : RecordNumInt code ok :' + str(rec_num_int))
            try:
                details = {"result": "SUCCESS", "rec_num_int": str(rec_num_int), "exists": "N"}
                Audit.insertAudit(audit_user, "RecordNumInt", "RECORD", None, "SUCCESS", details, "R")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : RecordNumInt ERROR audit ok err=' + str(err))
            return compose_ret(0, Constants.cst_content_type_json, 200)
