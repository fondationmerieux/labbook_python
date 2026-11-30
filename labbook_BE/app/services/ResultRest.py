# -*- coding:utf-8 -*-
import logging

from datetime import datetime
from flask import request
from flask_restful import Resource

from app.models.General import compose_ret
from app.models.Logs import Logs
from app.models.Audit import Audit
from app.models.Analysis import Analysis
from app.models.Analyzer import Analyzer
from app.models.Constants import Constants
from app.models.Dict import Dict
from app.models.External import External
from app.models.File import File
from app.models.Patient import Patient
from app.models.Pdf import Pdf
from app.models.Record import Record
from app.models.Result import Result
from app.models.Setting import Setting
from app.models.User import User
from app.models.Various import Various
from app.security.oauth_routes import require_oauth


# Names exported when this module is imported with "*" (see app/__init__.py).
# Without __all__, "import *" also brings in this module's own imports
# (Constants, datetime, logging...) and they leak into the caller.
__all__ = [
    'ResultValue',
    'ResultList',
    'ResultRecord',
    'ResultCreate',
    'ResultValid',
    'ResultReset',
    'ResultCancel',
    'ResultHisto',
    'ResultPrevious',
    'ResultFromExt',
]


class ResultValue(Resource):
    log = logging.getLogger('log_services')

    @require_oauth()
    def post(self):
        """
        Save the values typed for results.

        Body:
            list_answer (list): items with id_res, id_owner and value.

        Returns:
            200: empty body.
            400: list_answer missing.
            500: update failed, the items before it are kept.
        """
        audit_user = request.oauth_user

        # Only a user allowed to save results saves them
        if not User.hasRight(audit_user, 'RECORD_15'):
            self.log.error(Logs.fileline() + ' : ResultValue ERROR forbidden')
            return compose_ret('', Constants.cst_content_type_json, 403)
        args = request.get_json()

        if 'list_answer' not in args:
            self.log.error(Logs.fileline() + ' : TRACE Result ERROR list_answer missing')
            try:
                details = {"result": "ERROR", "reason": "ARGS_MISSING", "missing": "list_answer"}
                Audit.insertAudit(audit_user, "ResultValue", "RESULT", None, "ERROR", details, "U")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : ResultValue ERROR audit args missing err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 400)

        id_res_list = []
        for answer in args['list_answer']:
            id_res_list.append(answer['id_res'])
            ret = Result.updateResult(id_data=answer['id_res'],
                                      id_owner=answer['id_owner'],
                                      valeur=answer['value'])

            if ret is False:
                self.log.error(Logs.fileline() + ' : TRACE Result updateResult ERROR')
                try:
                    details = {"result": "ERROR", "reason": "UPDATE_FAILED", "id_res": answer.get('id_res')}
                    Audit.insertAudit(audit_user, "ResultValue", "RESULT", answer.get('id_res'), "ERROR", details, "U")
                except Exception as err:
                    self.log.error(Logs.fileline() + ' : ResultValue ERROR audit update err=' + str(err))
                return compose_ret('', Constants.cst_content_type_json, 500)

        self.log.info(Logs.fileline() + ' : TRACE Result')
        try:
            details = {"result": "SUCCESS", "action": "UPDATE", "count": len(id_res_list)}
            Audit.insertAudit(audit_user, "ResultValue", "RESULT", None, "SUCCESS", details, "U")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : ResultValue ERROR audit success err=' + str(err))
        return compose_ret('', Constants.cst_content_type_json)


class ResultList(Resource):
    log = logging.getLogger('log_services')

    @require_oauth()
    def post(self):
        """
        List results with their last validation, the validating user, the possible answers of
        dictionary results and the patient codes.

        Body:
            date_beg (str): start of the period.
            date_end (str): end of the period.
            other filters of Result.getResultList (optional).

        Returns:
            200: list of results, labels translated.
            400: date_beg or date_end missing.
        """
        audit_user = request.oauth_user

        # Laboratory screen: a prescriber never reads it
        if User.getCallerPrescriber(audit_user) is not None:
            self.log.error(Logs.fileline() + ' : ResultList ERROR forbidden to a prescriber')
            return compose_ret('', Constants.cst_content_type_json, 403)
        args = request.get_json()

        if not args or 'date_beg' not in args or 'date_end' not in args:
            self.log.error(Logs.fileline() + ' : ResultList args missing')
            try:
                details = {"result": "ERROR", "reason": "ARGS_MISSING", "keys": list((args or {}).keys())}
                Audit.insertAudit(audit_user, "ResultList", "RESULT", None, "ERROR", details, "R")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : ResultList ERROR audit args missing err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 400)

        # convert isodate format to ymd format
        # args['date_beg'] = datetime.strptime(args['date_beg'], Constants.cst_isodate).strftime(Constants.cst_date_ymd)
        # args['date_end'] = datetime.strptime(args['date_end'], Constants.cst_isodate).strftime(Constants.cst_date_ymd)

        l_results = Result.getResultList(args)

        self.log.debug(Logs.fileline() + ' : DEBUG ResultList l_results=' + str(l_results))

        if not l_results:
            self.log.error(Logs.fileline() + ' : TRACE ResultList not found')

        Various.useLangDB()

        for result in l_results:
            # TRANSLATION
            if result['nom']:
                name = result['nom']
                result['nom'] = _(name.strip())

            if result['famille']:
                fam = result['famille']
                result['famille'] = _(fam.strip())

            if result['libelle']:
                libel = result['libelle']
                result['libelle'] = _(libel.strip())

            if result['commentaire']:
                comment = result['commentaire']
                result['commentaire'] = _(comment.strip())

            if result['rec_date_receipt']:
                result['rec_date_receipt'] = datetime.strftime(result['rec_date_receipt'], '%Y-%m-%d')

            if result['date_prescr']:
                result['date_prescr'] = datetime.strftime(result['date_prescr'], '%Y-%m-%d')

            # Get validation info
            result['validation'] = Result.getResultValidation(result['id_res'])

            if result['validation']['date_validation']:
                result['validation']['date_res'] = datetime.strftime(result['validation']['date_validation'], Constants.cst_dt_HMS)
                result['validation']['date_validation'] = datetime.strftime(result['validation']['date_validation'], '%Y-%m-%d')

            # Replace None by empty string
            for key, value in list(result['validation'].items()):
                if result['validation'][key] is None:
                    result['validation'][key] = ''
                elif key == 'label_motif':
                    result['validation'][key] = _(result['validation'][key].strip())

            # Get identity from user who validated this result
            result['user'] = User.getUserDetails(result['validation']['utilisateur'])

            if result['user']:
                # Replace None by empty string
                for key, value in list(result['user'].items()):
                    if result['user'][key] is None:
                        result['user'][key] = ''
                    if key == 'birth' and result['user'][key]:
                        result['user'][key] = datetime.strftime(result['user'][key], '%Y-%m-%d')
                    if key == 'last_eval' and result['user'][key]:
                        result['user'][key] = datetime.strftime(result['user'][key], '%Y-%m-%d')
                    if key == 'arrived' and result['user'][key]:
                        result['user'][key] = datetime.strftime(result['user'][key], '%Y-%m-%d')

            # Get status labels of record
            tmp = Various.getDicoById(str(result['stat']))
            result['stat_label'] = tmp['label']

            # Get result answer
            type_res             = ''
            result['unit']       = ''
            result['res_answer'] = []

            # Get unit label
            if result['unite']:
                unit = Various.getDicoById(result['unite'])

                # get short_label (without prefix "dico_") in type_res
                if unit and unit['label']:
                    result['unit'] = unit['label']

            # Get unit2 label
            if result['unite2']:
                unit2 = Various.getDicoById(result['unite2'])

                # get short_label (without prefix "dico_") in type_res
                if unit2 and unit2['label']:
                    result['unit2'] = unit2['label']

            if result['type_resultat']:
                type_res = Various.getDicoById(result['type_resultat'])

                # get short_label (without prefix "dico_") in type_res
                if type_res and type_res['short_label'].startswith("dico_"):
                    type_res = type_res['short_label'][5:]
                else:
                    type_res = ''

            # init list of answer
            if type_res:
                result['res_answer'] = Dict.getDictDetails(str(type_res))

            # add info patient
            pat = Patient.getPatient(result['id_patient'])

            if pat:
                result['patient'] = pat['pat_code']

                if pat['pat_code_lab']:
                    result['patient'] += ' / ' + pat['pat_code_lab']
            else:
                result['patient'] = ''

            # Replace None by empty string
            for key, value in list(result.items()):
                if result[key] is None:
                    result[key] = ''

        self.log.info(Logs.fileline() + ' : TRACE ResultList')
        try:
            details = {"result": "SUCCESS", "action": "QUERY", "count": len(l_results),
                       "date_beg": args.get('date_beg'), "date_end": args.get('date_end')}
            Audit.insertAudit(audit_user, "ResultList", "RESULT", None, "SUCCESS", details, "R")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : ResultList ERROR audit success err=' + str(err))
        return compose_ret(l_results, Constants.cst_content_type_json)


class ResultRecord(Resource):
    log = logging.getLogger('log_services')

    @require_oauth()
    def post(self, id_rec):
        """
        Return the results of a record with their last validation and the values received from analyzers.

        Args:
            id_rec (int): record id.

        Body (optional):
            link_fam (list): family ids to filter by.

        Returns:
            200: list of results, labels translated, analyzer values in l_res_analyzer.
            404: no result in this record.
        """
        audit_user = request.oauth_user

        # Laboratory screen: a prescriber never reads it
        if User.getCallerPrescriber(audit_user) is not None:
            self.log.error(Logs.fileline() + ' : ResultRecord ERROR forbidden to a prescriber')
            return compose_ret('', Constants.cst_content_type_json, 403)
        args = request.get_json()

        link_fam = []

        if args and 'link_fam' in args:
            link_fam = args['link_fam']

        l_results = Result.getResultRecord(id_rec, True, link_fam)

        if not l_results:
            self.log.error(Logs.fileline() + ' : ResultRecord ERROR not found')
            try:
                details = {"result": "ERROR", "reason": "NOT_FOUND", "id_rec": int(id_rec), "link_fam": link_fam}
                Audit.insertAudit(audit_user, "ResultRecord", "RECORD", int(id_rec), "ERROR", details, "R")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : ResultRecord ERROR audit not found err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 404)

        Various.useLangDB()

        for result in l_results:
            # TRANSLATION
            if result['nom']:
                name = result['nom']
                result['nom'] = _(name.strip())

            if result['famille']:
                fam = result['famille']
                result['famille'] = _(fam.strip())

            if result['libelle']:
                libel = result['libelle']
                result['libelle'] = _(libel.strip())

            if result['commentaire']:
                comment = result['commentaire']
                result['commentaire'] = _(comment.strip())

            if result['rec_date_receipt']:
                result['rec_date_receipt'] = datetime.strftime(result['rec_date_receipt'], '%Y-%m-%d')

            if result['date_prescr']:
                result['date_prescr'] = datetime.strftime(result['date_prescr'], '%Y-%m-%d')

            # Get validation info
            result['validation'] = Result.getResultValidation(result['id_res'])

            if result['validation']['date_validation']:
                result['validation']['date_res'] = datetime.strftime(result['validation']['date_validation'], Constants.cst_dt_HMS)
                result['validation']['date_validation'] = datetime.strftime(result['validation']['date_validation'], '%Y-%m-%d')

            # Replace None by empty string
            for key, value in list(result['validation'].items()):
                if result['validation'][key] is None:
                    result['validation'][key] = ''
                elif key == 'label_motif':
                    result['validation'][key] = _(result['validation'][key].strip())
                elif key == 'commentaire':
                    result['validation'][key] = result['validation'][key].strip()

            # Get identity from user who validated this result
            result['user'] = User.getUserDetails(result['validation']['utilisateur'])

            if result['user']:
                # Replace None by empty string
                for key, value in list(result['user'].items()):
                    if result['user'][key] is None:
                        result['user'][key] = ''
                    if key == 'birth' and result['user'][key]:
                        result['user'][key] = datetime.strftime(result['user'][key], '%Y-%m-%d')
                    if key == 'last_eval' and result['user'][key]:
                        result['user'][key] = datetime.strftime(result['user'][key], '%Y-%m-%d')
                    if key == 'arrived' and result['user'][key]:
                        result['user'][key] = datetime.strftime(result['user'][key], '%Y-%m-%d')

            # Get status labels of record
            tmp = Various.getDicoById(str(result['stat']))
            result['stat_label'] = tmp['label']

            # Replace None by empty string
            for key, value in list(result.items()):
                if result[key] is None:
                    result[key] = ''

            # get result from analyzer with id_samp
            if result['id_samp']:
                result['l_res_analyzer'] = Analyzer.getAnalyzerResultsBySample(result['id_samp'])

                for res in result['l_res_analyzer']:
                    # Replace None by empty string
                    for key, value in list(res.items()):
                        if res[key] is None:
                            res[key] = ''

                    if isinstance(res.get('anr_date'), datetime):
                        res['anr_date'] = res['anr_date'].strftime(Constants.cst_dt_HM)

        self.log.info(Logs.fileline() + ' : ResultRecord id_rec=' + str(id_rec))
        try:
            details = {"result": "SUCCESS", "action": "VIEW", "id_rec": int(id_rec), "link_fam": link_fam}
            Audit.insertAudit(audit_user, "ResultRecord", "RESULT", int(id_rec), "SUCCESS", details, "R")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : ResultRecord ERROR audit success err=' + str(err))
        return compose_ret(l_results, Constants.cst_content_type_json, 200)


class ResultCreate(Resource):
    log = logging.getLogger('log_services')

    @require_oauth()
    def post(self, id_rec):
        """
        Create the empty results of a record, one per variable of each analysis, each with an
        administrative validation.

        Args:
            id_rec (int): record id.

        Body:
            id_owner (int): user making the change.
            user_role (str): required, not used.
            list_ref (list, optional): only these analyses (ref_analyse), the last request of each one.
                                       Every analysis of the record otherwise.

        Returns:
            200: empty body.
            400: id_owner or user_role missing.
            404: no analysis.
            500: database write failed, the results before it are kept.
        """
        audit_user = request.oauth_user

        # Analyses added from a new request or with the add analyses right
        if not User.hasRight(audit_user, 'RECORD_11', 'RECORD_12', 'RECORD_17'):
            self.log.error(Logs.fileline() + ' : ResultCreate ERROR forbidden')
            return compose_ret('', Constants.cst_content_type_json, 403)
        args = request.get_json()

        if 'id_owner' not in args or 'user_role' not in args:
            self.log.error(Logs.fileline() + ' : ResultCreate ERROR args missing')
            try:
                details = {"result": "ERROR", "reason": "ARGS_MISSING", "id_rec": id_rec}
                Audit.insertAudit(audit_user, "ResultCreate", "RESULT", int(id_rec), "ERROR", details, "C")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : ResultCreate ERROR audit args missing err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 400)

        type_validation = 250  # Administrative validation

        l_created_res = []
        l_created_valid = []

        # In case of add new analysis
        if 'list_ref' in args:
            l_ana = args['list_ref']
            # GET last id_data in sigl_04_data with ref_analyse
            for ana in l_ana:
                req_ana = Analysis.getLastAnalysisReqByRefAna(ana['ref_analyse'])
                ana['id_data'] = req_ana['id_data']
        else:
            # get list of all analysis for this record (even samples)
            l_ana = Analysis.getAnalysisReq(id_rec, 'A')

        if not l_ana:
            self.log.error(Logs.fileline() + ' : ' + 'ResultCreate ERROR l_ana not found')
            try:
                details = {"result": "ERROR", "reason": "NOT_FOUND", "id_rec": int(id_rec), "step": "getAnalysisReq"}
                Audit.insertAudit(audit_user, "ResultCreate", "RESULT", int(id_rec), "ERROR", details, "C")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : ResultCreate ERROR audit not found err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 404)

        # Loop on list_ana
        for ana in l_ana:
            l_ref = Analysis.getRefVariable(ana['ref_analyse'])

            for ref in l_ref:
                if ref and ref['id_refvariable']:
                    ret = Result.insertResult(id_owner=args['id_owner'],
                                              id_analyse=ana['id_data'],
                                              ref_variable=ref['id_refvariable'],
                                              obligatoire=ref['obligatoire'])

                    if ret <= 0:
                        self.log.error(Logs.alert() + ' : ResultCreate ERROR  insert result')
                        try:
                            details = {"result": "ERROR", "reason": "INSERT_RESULT_FAILED",
                                       "id_rec": id_rec, "id_analyse": ana.get('id_data'),
                                       "id_refvariable": ref.get('id_refvariable')}
                            Audit.insertAudit(audit_user, "ResultCreate", "RESULT", int(id_rec), "ERROR", details, "C")
                        except Exception as err:
                            self.log.error(Logs.fileline() + ' : ResultCreate ERROR audit insert result err=' + str(err))
                        return compose_ret('', Constants.cst_content_type_json, 500)

                    res = {}
                    res['id_res'] = ret

                    l_created_res.append(int(res['id_res']))

                    # insert corresponding validation
                    ret = Result.insertValidation(id_owner=args['id_owner'],
                                                  id_resultat=res['id_res'],
                                                  date_validation=datetime.strftime(datetime.now(), "%Y-%m-%d %H:%M:%S"),
                                                  utilisateur=args['id_owner'],
                                                  valeur=None,
                                                  type_validation=type_validation,
                                                  commentaire=None,
                                                  motif_annulation=None)

                    if ret <= 0:
                        self.log.error(Logs.alert() + ' : ResultCreate ERROR  insert validation')
                        try:
                            details = {"result": "ERROR", "reason": "INSERT_VALIDATION_FAILED",
                                       "id_rec": id_rec, "id_res": res['id_res']}
                            Audit.insertAudit(audit_user, "ResultCreate", "RESULT", int(id_rec), "ERROR", details, "C")
                        except Exception as err:
                            self.log.error(Logs.fileline() + ' : ResultCreate ERROR audit insert validation err=' + str(err))
                        return compose_ret('', Constants.cst_content_type_json, 500)

                    res = {}
                    res['id_valid'] = ret

                    l_created_valid.append(int(res['id_valid']))

        self.log.info(Logs.fileline() + ' : TRACE ResultCreate')
        try:
            details = {"result": "SUCCESS", "action": "CREATE", "id_rec": int(id_rec),
                       "count_res": len(l_created_res), "count_valid": len(l_created_valid),
                       "id_res_list": l_created_res, "id_valid_list": l_created_valid}
            Audit.insertAudit(audit_user, "ResultCreate", "RESULT", int(id_rec), "SUCCESS", details, "C")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : ResultCreate ERROR audit success err=' + str(err))
        return compose_ret('', Constants.cst_content_type_json)


class ResultValid(Resource):
    log = logging.getLogger('log_services')

    @require_oauth()
    def post(self, type_valid, id_rec):
        """
        Validate results technically or biologically and update the record status. A biological
        validation also creates the report and its PDF, a PDF failure is only logged.

        Args:
            type_valid (str): 'T' technical, 'B' biological.
            id_rec (int): record id.

        Body:
            list_valid (list): items with id_res, id_owner, user_valid, date_valid and value.
            template (str): report template, for 'B'.
            reedit (str): 'Y' or 'N', for 'B'.
            comm_valid (str): validation comment, required for 'B'.

        Returns:
            200: empty body.
            400: list_valid missing, or template, reedit or comm_valid missing for 'B'.
            500: unknown type_valid, or database write failed.
        """
        audit_user = request.oauth_user

        # Technical validation needs RECORD_9, biological validation RECORD_6
        if not User.hasRight(audit_user, 'RECORD_6' if type_valid == 'B' else 'RECORD_9'):
            self.log.error(Logs.fileline() + ' : ResultValid ERROR forbidden')
            return compose_ret('', Constants.cst_content_type_json, 403)
        args = request.get_json()

        # the technical validation screens send list_valid only
        if 'list_valid' not in args or \
           (type_valid == 'B' and ('template' not in args or 'reedit' not in args or 'comm_valid' not in args)):
            self.log.error(Logs.fileline() + ' : TRACE ResultValid ERROR list_valid missing')
            try:
                details = {"result": "ERROR", "reason": "ARGS_MISSING", "type_valid": type_valid, "id_rec": int(id_rec)}
                Audit.insertAudit(audit_user, "ResultValid", "RESULT", int(id_rec), "ERROR", details, "U")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : ResultValid ERROR audit args missing err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 400)

        if type_valid == 'T':
            type_validation = 251  # Technical result
            stat_rec = 254         # Technical record
            comment = None
        elif type_valid == 'B':
            type_validation = 252  # Biological result
            stat_rec = 256         # Biological record

            # kept: the report reads it back through getResultValidation
            if args['comm_valid']:
                comment = args['comm_valid']
            else:
                comment = None
        else:
            self.log.error(Logs.fileline() + ' : TRACE ResultValid type_valid ERROR')
            try:
                details = {"result": "ERROR", "reason": "TYPE_VALID_INVALID", "type_valid": type_valid,
                           "id_rec": int(id_rec)}
                Audit.insertAudit(audit_user, "ResultValid", "RESULT", int(id_rec), "ERROR", details, "U")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : ResultValid ERROR audit type_valid err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 500)

        id_valid_list = []
        id_file = None

        # VALIDATION : insert validation
        for valid in args['list_valid']:
            id_owner = valid['id_owner']
            ret = Result.insertValidation(id_owner=valid['id_owner'],
                                          id_resultat=valid['id_res'],
                                          date_validation=valid['date_valid'],
                                          utilisateur=valid['user_valid'],
                                          valeur=valid['value'],
                                          type_validation=type_validation,
                                          commentaire=comment,
                                          motif_annulation=None)

            if ret <= 0:
                self.log.error(Logs.fileline() + ' : TRACE ResultValid insertValidation ERROR')
                try:
                    details = {"result": "ERROR", "reason": "INSERT_VALIDATION_FAILED", "type_valid": type_valid,
                               "id_rec": int(id_rec), "id_res": valid.get('id_res')}
                    Audit.insertAudit(audit_user, "ResultValid", "RESULT", int(id_rec), "ERROR", details, "U")
                except Exception as err:
                    self.log.error(Logs.fileline() + ' : ResultValid ERROR audit insertValidation err=' + str(err))
                return compose_ret('', Constants.cst_content_type_json, 500)

            res = {}
            res['id_valid'] = ret

            id_valid_list.append(int(ret))

        # check if it was the last validation to do
        # 08/03/2023 no filter with link_fam to be sure to keep correct record status
        l_res = Result.getResultRecord(id_rec)

        if not l_res:
            self.log.error(Logs.fileline() + ' : TRACE ResultValid getResultRecord ERROR')
            try:
                details = {"result": "ERROR", "reason": "GET_RESULT_RESULT_FAILED", "type_valid": type_valid,
                           "id_rec": int(id_rec)}
                Audit.insertAudit(audit_user, "ResultValid", "RESULT", int(id_rec), "ERROR", details, "U")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : ResultValid ERROR audit getResultRecord err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 500)

        for res in l_res:
            last_type = Result.getLastTypeValidation(res['id_ana'])
            if last_type:
                if type_valid == 'T' and last_type['type_validation'] == 250:
                    stat_rec = 253  # Technical intermediate record
                elif type_valid == 'B' and last_type['type_validation'] < 252:
                    stat_rec = 255  # biological intermediate record

        # RESULT : update status record
        ret = Record.updateRecordStat(id_rec, stat_rec)

        if not ret:
            self.log.error(Logs.fileline() + ' : ERROR ResultValid record stat update')
            try:
                details = {"result": "ERROR", "reason": "UPDATE_RESULT_STAT_FAILED", "type_valid": type_valid,
                           "id_rec": int(id_rec), "stat_rec": int(stat_rec)}
                Audit.insertAudit(audit_user, "ResultValid", "RECORD", int(id_rec), "ERROR", details, "U")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : ResultValid ERROR audit updateRecordStat err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 500)

        # REPORT PART
        if type_valid == 'B':
            tpl = Setting.getTemplateByFile(args['template'])

            id_tpl = 0

            if tpl:
                id_tpl = tpl['tpl_ser']

            ret = File.insertFileReport(id_owner=id_owner,
                                        id_dos=id_rec,
                                        doc_type=257,
                                        id_tpl=id_tpl)

            if ret <= 0:
                self.log.error(Logs.fileline() + ' : TRACE ResultValid insertFileReport ERROR')
                try:
                    details = {"result": "ERROR", "reason": "INSERT_FILE_REPORT_FAILED", "type_valid": type_valid,
                               "id_rec": int(id_rec), "id_tpl": int(id_tpl)}
                    Audit.insertAudit(audit_user, "ResultValid", "FILE", int(id_rec), "ERROR", details, "U")
                except Exception as err:
                    self.log.error(Logs.fileline() + ' : ResultValid ERROR audit insertFileReport err=' + str(err))
                return compose_ret('', Constants.cst_content_type_json, 500)

            res = {}
            res['id_file'] = ret

            id_file = int(ret)

            # Get uuid filename and create pdf
            fileReport = File.getFileReport(id_rec)

            if fileReport:
                Pdf.getPdfReport(id_rec, args['template'], fileReport['file'], args['reedit'])

        self.log.info(Logs.fileline() + ' : TRACE ResultValid')
        try:
            details = {"result": "SUCCESS", "action": "VALIDATE", "type_valid": type_valid, "id_rec": int(id_rec),
                       "stat_rec": int(stat_rec), "count_valid": len(id_valid_list), "id_valid_list": id_valid_list,
                       "id_file": id_file}
            Audit.insertAudit(audit_user, "ResultValid", "RESULT", int(id_rec), "SUCCESS", details, "U")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : ResultValid ERROR audit success err=' + str(err))
        return compose_ret('', Constants.cst_content_type_json)


class ResultReset(Resource):
    log = logging.getLogger('log_services')

    @require_oauth()
    def post(self, id_rec):
        """
        Clear the value of a result and send it back to administrative validation. The record goes
        back to the intermediate administrative status and is flagged as modified.

        Args:
            id_rec (int): record id.

        Body:
            id_owner (int): user making the change.
            id_res (int): result id.

        Returns:
            200: empty body.
            400: a field is missing.
            500: database write failed.
        """
        audit_user = request.oauth_user

        # Reset of a result: technical or biological validation right
        if not User.hasRight(audit_user, 'RECORD_9', 'RECORD_6'):
            self.log.error(Logs.fileline() + ' : ResultReset ERROR forbidden')
            return compose_ret('', Constants.cst_content_type_json, 403)
        args = request.get_json()

        if 'id_owner' not in args or 'id_res' not in args:
            self.log.error(Logs.fileline() + ' : TRACE ResultReset ERROR args missing')
            try:
                details = {"result": "ERROR", "reason": "ARGS_MISSING", "id_rec": int(id_rec)}
                Audit.insertAudit(audit_user, "ResultReset", "RESULT", int(id_rec), "ERROR", details, "U")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : ResultReset ERROR audit args missing err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 400)

        # Update value of result
        ret = Result.updateResult(id_data=args['id_res'],
                                  id_owner=args['id_owner'],
                                  valeur=None)

        if ret is False:
            self.log.error(Logs.fileline() + ' : TRACE ResultReset updateResult ERROR')
            try:
                details = {"result": "ERROR", "reason": "UPDATE_RESULT_FAILED", "id_rec": int(id_rec),
                           "id_res": args.get('id_res')}
                Audit.insertAudit(audit_user, "ResultReset", "RESULT", args.get('id_res'), "ERROR", details, "U")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : ResultReset ERROR audit updateResult err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 500)

        # Insert new validation
        ret = Result.insertValidation(id_owner=args['id_owner'],
                                      id_resultat=args['id_res'],
                                      date_validation=datetime.strftime(datetime.now(), "%Y-%m-%d %H:%M:%S"),
                                      utilisateur=args['id_owner'],
                                      valeur=None,
                                      type_validation=250,
                                      commentaire=None,
                                      motif_annulation=None)

        if ret <= 0:
            self.log.error(Logs.fileline() + ' : TRACE ResultReset insertValidation ERROR')
            try:
                details = {"result": "ERROR", "reason": "INSERT_VALIDATION_FAILED", "id_rec": int(id_rec),
                           "id_res": args.get('id_res')}
                Audit.insertAudit(audit_user, "ResultReset", "RESULT", args.get('id_res'), "ERROR", details, "U")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : ResultReset ERROR audit insertValidation err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 500)

        res = {}
        res['id_valid'] = ret

        # Update record status to status administrative intermediate
        stat_rec = 253

        # update status record
        ret = Record.updateRecordStat(id_rec, stat_rec)

        if not ret:
            self.log.error(Logs.fileline() + ' : ERROR ResultReset record stat update')
            try:
                details = {"result": "ERROR", "reason": "UPDATE_RESULT_STAT_FAILED", "id_rec": int(id_rec),
                           "id_res": args.get('id_res')}
                Audit.insertAudit(audit_user, "ResultReset", "RECORD", args.get('id_res'), "ERROR", details, "U")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : ResultReset ERROR audit updateRecordStat err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 500)

        # update modified record
        ret = Record.updateRecordModified(id_rec, 'Y')

        if not ret:
            self.log.error(Logs.fileline() + ' : ERROR ResultReset record modified update')
            try:
                details = {"result": "ERROR", "reason": "UPDATE_RESULT_MODIFIED_FAILED", "id_rec": int(id_rec),
                           "id_res": args.get('id_res')}
                Audit.insertAudit(audit_user, "ResultReset", "RECORD", args.get('id_res'), "ERROR", details, "U")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : ResultReset ERROR audit updateRecordModified err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 500)

        self.log.info(Logs.fileline() + ' : TRACE ResultReset')
        try:
            details = {"result": "SUCCESS", "action": "RESET", "id_rec": int(id_rec), "id_res": args.get('id_res'),
                       "id_valid": res.get('id_valid'), "stat_rec": int(stat_rec)}
            Audit.insertAudit(audit_user, "ResultReset", "RESULT", int(id_rec), "SUCCESS", details, "U")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : ResultValid ERROR audit success err=' + str(err))
        return compose_ret('', Constants.cst_content_type_json)


class ResultCancel(Resource):
    log = logging.getLogger('log_services')

    @require_oauth()
    def post(self, id_rec):
        """
        Cancel a validated result with a reason. The record goes back to the intermediate
        administrative status and is flagged as modified.

        Args:
            id_rec (int): record id.

        Body:
            id_owner (int): user making the change.
            id_res (int): result id.
            reason (int): cancellation reason.
            comment (str): comment.

        Returns:
            200: empty body.
            400: a field is missing.
            500: database write failed.
        """
        audit_user = request.oauth_user

        # Cancel of a validation: technical or biological validation right
        if not User.hasRight(audit_user, 'RECORD_9', 'RECORD_6'):
            self.log.error(Logs.fileline() + ' : ResultCancel ERROR forbidden')
            return compose_ret('', Constants.cst_content_type_json, 403)
        args = request.get_json()

        if 'id_owner' not in args or 'id_res' not in args or 'reason' not in args or 'comment' not in args:
            self.log.error(Logs.fileline() + ' : TRACE ResultCancel ERROR args missing')
            try:
                details = {"result": "ERROR", "reason": "ARGS_MISSING", "id_rec": int(id_rec)}
                Audit.insertAudit(audit_user, "ResultCancel", "RESULT", int(id_rec), "ERROR", details, "U")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : ResultCancel ERROR audit args missing err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 400)

        # Update value of result
        ret = Result.updateResult(id_data=args['id_res'],
                                  id_owner=args['id_owner'],
                                  valeur=None)

        if ret is False:
            self.log.error(Logs.fileline() + ' : TRACE ResultCancel updateResult ERROR')
            try:
                details = {"result": "ERROR", "reason": "UPDATE_RESULT_FAILED", "id_rec": int(id_rec),
                           "id_res": args.get('id_res')}
                Audit.insertAudit(audit_user, "ResultCancel", "RESULT", args.get('id_res'), "ERROR", details, "U")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : ResultCancel ERROR audit updateResult err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 500)

        # Insert new validation
        ret = Result.insertValidation(id_owner=args['id_owner'],
                                      id_resultat=args['id_res'],
                                      date_validation=datetime.strftime(datetime.now(), "%Y-%m-%d %H:%M:%S"),
                                      utilisateur=args['id_owner'],
                                      valeur=None,
                                      type_validation=252,
                                      commentaire=args['comment'],
                                      motif_annulation=args['reason'])

        if ret <= 0:
            self.log.error(Logs.fileline() + ' : TRACE ResultCancel insertValidation ERROR')
            try:
                details = {"result": "ERROR", "reason": "INSERT_VALIDATION_FAILED", "id_rec": int(id_rec),
                           "id_res": args.get('id_res')}
                Audit.insertAudit(audit_user, "ResultCancel", "RESULT", args.get('id_res'), "ERROR", details, "U")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : ResultCancel ERROR audit insertValidation err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 500)

        res = {}
        res['id_valid'] = ret

        # Update record status to status administrative intermediate
        stat_rec = 253

        # update status record
        ret = Record.updateRecordStat(id_rec, stat_rec)

        if not ret:
            self.log.error(Logs.fileline() + ' : ERROR ResultCancel record stat update')
            try:
                details = {"result": "ERROR", "reason": "UPDATE_RESULT_STAT_FAILED", "id_rec": int(id_rec),
                           "stat_rec": int(stat_rec)}
                Audit.insertAudit(audit_user, "ResultCancel", "RECORD", int(id_rec), "ERROR", details, "U")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : ResultCancel ERROR audit updateRecordStat err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 500)

        # update modified record
        ret = Record.updateRecordModified(id_rec, 'Y')

        if not ret:
            self.log.error(Logs.fileline() + ' : ERROR ResultCancel record modified update')
            try:
                details = {"result": "ERROR", "reason": "UPDATE_RESULT_MODIFIED_FAILED", "id_rec": int(id_rec)}
                Audit.insertAudit(audit_user, "ResultCancel", "RECORD", int(id_rec), "ERROR", details, "U")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : ResultCancel ERROR audit updateRecordModified err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 500)

        self.log.info(Logs.fileline() + ' : TRACE ResultCancel')
        try:
            details = {"result": "SUCCESS", "action": "CANCEL", "id_rec": int(id_rec), "id_res": args.get('id_res'),
                       "id_valid": res.get('id_valid'), "reason": args.get('reason'), "stat_rec": int(stat_rec)}
            Audit.insertAudit(audit_user, "ResultCancel", "RESULT", int(id_rec), "SUCCESS", details, "U")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : ResultCancel ERROR audit success err=' + str(err))
        return compose_ret('', Constants.cst_content_type_json)


class ResultHisto(Resource):
    log = logging.getLogger('log_services')

    @require_oauth()
    def get(self, id_res):
        """
        Return every validation of a result, with its type, cancellation reason and user.

        Args:
            id_res (int): result id.

        Returns:
            200: list of validations, dates as YYYY-MM-DD.
            404: no validation.
        """
        audit_user = request.oauth_user

        # Laboratory screen: a prescriber never reads it
        if User.getCallerPrescriber(audit_user) is not None:
            self.log.error(Logs.fileline() + ' : ResultHisto ERROR forbidden to a prescriber')
            return compose_ret('', Constants.cst_content_type_json, 403)
        l_valid = Result.getResultListValidation(id_res)

        if not l_valid:
            self.log.error(Logs.fileline() + ' : ' + 'ResultHisto ERROR not found')
            try:
                details = {"result": "ERROR", "reason": "NOT_FOUND", "id_res": int(id_res)}
                Audit.insertAudit(audit_user, "ResultHisto", "RESULT", int(id_res), "ERROR", details, "R")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : ResultHisto ERROR audit not found err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 404)

        for valid in l_valid:
            # Replace None by empty string
            for key, value in list(valid.items()):
                if valid[key] is None:
                    valid[key] = ''

            valid['dico_valid']  = Various.getDicoById(str(valid['type_validation']))
            valid['dico_cancel'] = Various.getDicoById(str(valid['motif_annulation']))

            valid['user'] = User.getUserDetails(valid['utilisateur'])

            if valid['user'] and valid['user']['birth']:
                valid['user']['birth'] = datetime.strftime(valid['user']['birth'], '%Y-%m-%d')

            if valid['user'] and valid['user']['last_eval']:
                valid['user']['last_eval'] = datetime.strftime(valid['user']['last_eval'], '%Y-%m-%d')

            if valid['user'] and valid['user']['arrived']:
                valid['user']['arrived'] = datetime.strftime(valid['user']['arrived'], '%Y-%m-%d')

            if valid['date_validation']:
                valid['date_validation'] = datetime.strftime(valid['date_validation'], '%Y-%m-%d')

        self.log.info(Logs.fileline() + ' : ResultHisto id_res=' + str(id_res))
        try:
            details = {"result": "SUCCESS", "action": "VIEW", "id_res": int(id_res), "count": len(l_valid)}
            Audit.insertAudit(audit_user, "ResultHisto", "RESULT", int(id_res), "SUCCESS", details, "R")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : ResultHisto ERROR audit success err=' + str(err))
        return compose_ret(l_valid, Constants.cst_content_type_json, 200)


class ResultPrevious(Resource):
    log = logging.getLogger('log_services')

    @require_oauth()
    def post(self):
        """
        Return the previous result of a patient for the same analysis and variable.

        Body:
            id_pat (int): patient id.
            ref_ana (int): analysis id.
            ref_var (int): variable id.
            id_res (int): current result, left out.
            res_type (int): result type, a dictionary value is translated.
            date_res (str, optional): only results before this date.

        Returns:
            200: previous result, empty when none.
            400: a field is missing.
        """
        audit_user = request.oauth_user

        # Laboratory screen: a prescriber never reads it
        if User.getCallerPrescriber(audit_user) is not None:
            self.log.error(Logs.fileline() + ' : ResultPrevious ERROR forbidden to a prescriber')
            return compose_ret('', Constants.cst_content_type_json, 403)
        args = request.get_json()

        res_prev = {}

        if 'id_pat' not in args or 'ref_ana' not in args or 'ref_var' not in args or 'id_res' not in args or \
           'res_type' not in args:
            self.log.error(Logs.fileline() + ' : TRACE ResultPrevious ERROR missing args')
            try:
                details = {"result": "ERROR", "reason": "ARGS_MISSING", "keys": list((args or {}).keys())}
                Audit.insertAudit(audit_user, "ResultPrevious", "RESULT", None, "ERROR", details, "R")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : ResultPrevious ERROR audit args missing err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 400)

        date_res = ''

        if 'date_res' in args:
            date_res = args['date_res']

        res_prev = Result.getPreviousResult(args['id_pat'], args['ref_ana'], args['ref_var'], args['id_res'], date_res)

        if res_prev:
            if res_prev['date_valid']:
                res_prev['date_valid'] = datetime.strftime(res_prev['date_valid'], Constants.cst_date_eu)

            Various.useLangDB()

            # Get label of value
            type_res = Various.getDicoById(args['res_type'])

            if type_res and type_res['short_label'].startswith("dico_"):
                type_res = type_res['short_label'][5:].strip()
            else:
                type_res = ''

            # interpreted previous value
            if type_res and res_prev and res_prev['valeur']:
                label_prev = Various.getDicoById(res_prev['valeur'])
                trans = label_prev['label'].strip()

                if trans:
                    res_prev['valeur'] = _(trans)
                else:
                    res_prev['valeur'] = ''

        self.log.info(Logs.fileline() + ' : ResultPrevious')
        try:
            details = {"result": "SUCCESS", "action": "QUERY", "found": "Y" if res_prev else "N",
                       "id_pat": args.get('id_pat'), "ref_ana": args.get('ref_ana'), "ref_var": args.get('ref_var'),
                       "id_res": args.get('id_res'), "date_res": date_res}
            Audit.insertAudit(audit_user, "ResultPrevious", "RESULT", args.get('id_res'), "SUCCESS", details, "R")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : ResultPrevious ERROR audit success err=' + str(err))
        return compose_ret(res_prev, Constants.cst_content_type_json, 200)


class ResultFromExt(Resource):
    log = logging.getLogger('log_services')

    @require_oauth('external/result')
    def get(self, id_rec):
        """
        Return the results of a record for third-party applications (scope external/result).

        Args:
            id_rec (int): record id.

        Query:
            validated (str): 'Y' keeps only the biologically validated results, anything else, the default,
                keeps them all as before.

        Returns:
            200: record_id, patient_code, patient_resource (references of the patient resource in the
                 outside systems), and analysis, each with its ana_code, loinc and its variables
                 (id_res, code_var, loinc, label, value, unit, validated_on, normal_min, normal_max,
                 interpretation, and possible_values for dictionary results).
            404: no result in this record.
        """
        audit_user = request.oauth_user
        l_res = {}

        self.log.info(Logs.fileline() + ' : ResultFromExt API access authorized')
        # Labels leave in the language of the reference data, not in French whatever the laboratory
        Various.useLangDB()
        # the caller asks for the validated results only, every result otherwise, as before
        validated = request.args.get('validated', 'N') == 'Y'
        l_results = Result.getResultRecord(id_rec, True, None, validated)

        if not l_results:
            self.log.error(Logs.fileline() + ' : ResultFromExt ERROR not found')
            try:
                details = {"result": "ERROR", "reason": "NOT_FOUND", "id_rec": int(id_rec)}
                Audit.insertAudit(audit_user, "ResultFromExtGet", "RESULT", int(id_rec), "ERROR", details, "R")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : ResultFromExt ERROR audit not found err=' + str(err))
            return compose_ret('', Constants.cst_content_type_json, 404)

        l_res = {"record_id": id_rec,
                 "patient_code": l_results[0]['patient_code'] if l_results[0]['patient_code'] else '',
                 "patient_resource": External.getRefsById('PATIENT_RESOURCE', l_results[0]['id_pat'])
                                     if l_results[0]['id_pat'] else [],
                 "analysis": []}
        ana_map = {}

        for res in l_results:
            id_ana = res['id_ana']

            if id_ana not in ana_map:
                # first occurrence
                ana_map[id_ana] = {
                    "ref_ana": res['ref_ana'],
                    "id_ana": id_ana,
                    "ana_code": res['ana_code'] if res.get('ana_code') else '',
                    "name": _(res['nom']) if res['nom'] else '',
                    "loinc": res['ana_loinc'] if res.get('ana_loinc') else '',
                    "variables": []
                }

            # resolve unit label using dico
            unit_label = None
            if res['unite']:
                dico = Various.getDicoById(res['unite'])
                if dico and "label" in dico:
                    unit_label = dico["label"]

            # default value
            value = res["valeur"]

            # handle dictionary-typed results
            possible_values = None
            if res.get("type_resultat"):
                dico_type = Various.getDicoById(res["type_resultat"])
                if dico_type and dico_type.get("short_label", "").startswith("dico_"):
                    # replace value by its label
                    val_dico = Various.getDicoById(value)
                    if val_dico and "label" in val_dico:
                        value = _(val_dico["label"])

                    # Get dictionary entries using class Dict
                    short_label = dico_type.get("short_label", "")

                    dict_name = short_label[5:]  # remove "dico_"
                    dict_entries = Dict.getDictDetails(dict_name)
                    possible_values = []
                    for entry in dict_entries:
                        possible_values.append({
                            "id": entry["id_data"],
                            "label": entry["label"]
                        })

            # Reference range of the laboratory, and the same rule as the validation screens,
            # out of range when both bounds and the value are readable numbers
            normal_min = res["normal_min"] if res.get("normal_min") else ''
            normal_max = res["normal_max"] if res.get("normal_max") else ''
            interpretation = ''

            if normal_min != '' and normal_max != '':
                try:
                    number = float(str(value).replace(',', '.'))

                    if number < float(normal_min):
                        interpretation = 'low'
                    elif number > float(normal_max):
                        interpretation = 'high'
                    else:
                        interpretation = 'normal'
                except (TypeError, ValueError):
                    interpretation = ''

            var_data = {
                "id_res": res["id_res"],
                "id_var": res["id_data"],
                "code_var": res["code_var"],
                "loinc": res["var_loinc"] if res.get("var_loinc") else '',
                "label": _(res["libelle"]) if res["libelle"] else '',
                "value": value,
                "unit": unit_label,
                "validated_on": res["date_valid"].strftime(Constants.cst_dt_HMS) if res.get("date_valid") else '',
                "normal_min": normal_min,
                "normal_max": normal_max,
                "interpretation": interpretation
            }

            if possible_values:
                var_data["possible_values"] = possible_values

            ana_map[id_ana]["variables"].append(var_data)

        l_res["analysis"] = list(ana_map.values())

        self.log.info(Logs.fileline() + ' : ResultFromExt id_rec=' + str(id_rec))
        try:
            details = {"result": "SUCCESS", "action": "VIEW", "id_rec": int(id_rec),
                       "count_analysis": len(l_res.get("analysis", []))}
            Audit.insertAudit(audit_user, "ResultFromExtGet", "RESULT", int(id_rec), "SUCCESS", details, "R")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : ResultFromExt ERROR audit success err=' + str(err))
        return compose_ret(l_res, Constants.cst_content_type_json, 200)

    @require_oauth('external/result')
    def post(self, id_rec):
        """
        Save result values sent by a third-party application (scope external/result).
        The results are not checked against id_rec.

        Args:
            id_rec (int): record id, sent back only.

        Body:
            list_results (list): items with id_res and value.

        Returns:
            record_id, updated and errors, with
            200: every result saved.
            207: some results saved.
            400: list_results missing, or no result saved.
        """
        audit_user = request.oauth_user
        args = request.get_json()
        self.log.info(Logs.fileline() + ' : DEBUG args= ' + str(args))

        if 'list_results' not in args:
            self.log.error(Logs.fileline() + ' : ResultFromExt ERROR args missing')
            try:
                details = {"result": "ERROR", "reason": "ARGS_MISSING", "id_rec": int(id_rec),
                           "missing": "list_results"}
                Audit.insertAudit(audit_user, "ResultFromExtPost", "RESULT", int(id_rec), "ERROR", details, "U")
            except Exception as err:
                self.log.error(Logs.fileline() + ' : ResultFromExt ERROR audit args missing err=' + str(err))
            err = {"error": "list_results missing"}
            return compose_ret(err, Constants.cst_content_type_json, 400)

        self.log.info(Logs.fileline() + ' : ResultFromExt API access authorized')

        updated = []
        errors = []

        for res in args['list_results']:
            id_res = res.get("id_res")
            value = res.get("value")

            if id_res is None or value is None:
                errors.append({"id_res": id_res, "error": "Missing id_res or value"})
                continue

            try:
                ok = Result.updateResult(id_data=id_res, id_owner=0, valeur=value)
                if ok is True:
                    updated.append(str(id_res))
                else:
                    errors.append({"id_res": id_res, "error": "updateResult failed"})
            except Exception as e:
                self.log.error(Logs.fileline() + f" : Exception while updating result {id_res} - {e}")
                errors.append({"id_res": id_res, "error": str(e)})

        # Composition du retour en dehors de compose_ret
        response_data = {
            "record_id": id_rec,
            "updated": updated,
            "errors": errors
        }

        if updated and errors:
            status_code = 207  # partial success
        elif updated and not errors:
            status_code = 200  # full success
        elif errors and not updated:
            status_code = 400  # full failure (client-side issue)
        else:
            status_code = 500  # unexpected, should not occur

        self.log.info(Logs.fileline() + f' : ResultFromExt updated={updated} errors={errors}')
        try:
            is_success = status_code in (200, 207)
            reason = None
            if not is_success:
                reason = "UPDATE_FAILED" if status_code == 400 else "UNEXPECTED_ERROR"

            details = {"result": "SUCCESS" if is_success else "ERROR",
                       "reason": reason,
                       "action": "UPDATE", "id_rec": int(id_rec), "status_code": int(status_code),
                       "updated_count": len(updated), "error_count": len(errors),
                       "updated": updated, "errors": errors}

            if details.get("reason") is None:
                details.pop("reason", None)

            Audit.insertAudit(audit_user, "ResultFromExtPost", "RESULT", int(id_rec),
                              "SUCCESS" if is_success else "ERROR", details, "U")
        except Exception as err:
            self.log.error(Logs.fileline() + ' : ResultFromExt ERROR audit success err=' + str(err))
        return compose_ret(response_data, Constants.cst_content_type_json, status_code)
