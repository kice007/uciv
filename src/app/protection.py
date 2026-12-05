"""
Protection des formulaires publics : une adresse IP qui se comporte comme un robot ou qui attaque est bloquée.

Motifs de blocage (pour `DUREE_BLOCAGE`, puis l'adresse est de nouveau acceptée) :
- le champ piège est rempli ;
- le formulaire est envoyé en moins de quelques secondes après son affichage ;
- plus de `RAFALE` envois en `RAFALE_FENETRE` secondes, tous formulaires confondus ;
- un champ contient un lien, ou un motif d'injection (SQL, HTML, JavaScript, gabarit, chemin de fichier).

Le blocage ne porte que sur les envois des formulaires : les pages restent lisibles (sur mobile, plusieurs personnes partagent
souvent la même adresse) et la connexion à l'administration garde son propre limiteur, pour que l'équipe ne puisse pas s'enfermer
dehors. Les personnes connectées à l'administration ne sont jamais bloquées. Les blocages se gèrent dans le back-office
(« Adresses bloquées » : en ajouter, en lever).

Les caractères inattendus dans un nom ou un numéro ne bloquent pas : le formulaire affiche une erreur (voir app/forms.py).
L'injection SQL est par ailleurs impossible avec l'ORM de Django, qui sépare toujours les données de la requête.
"""
import ipaddress
import re
import time
from datetime import timedelta
from functools import wraps

from django.core import signing
from django.db.models import Q
from django.shortcuts import render
from django.utils import timezone

from . import content
from . import seo as referencement
from .mesure import signaler, signaler_piege
from .models import AdresseBloquee
from .ratelimit import adresse_client, attente

DUREE_BLOCAGE = timedelta(hours=24)
RAFALE = 10                      # envois acceptés (ou refusés par le limiteur) avant blocage
RAFALE_FENETRE = 10 * 60
SEL_JETON = 'uciv.formulaire'
# Champs techniques : leur contenu n'est pas écrit par la personne.
CHAMPS_IGNORES = ('csrfmiddlewaretoken', 'jeton_envoi', 'site_web', 'suivant')
LONGUEUR_EXAMINEE = 5000

ADRESSE_EMAIL = re.compile(r'(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+')
# Le site lui-même peut être cité (mais pas « uciv.org.autre-domaine »).
SITE_UCIV = re.compile(r'(?<![\w.-])(?:(?i:https?://))?(?:(?i:www\.))?(?i:uciv\.org)(?![\w-])(?!\.\w)(?:/\S*)?')
LIEN = re.compile(
    r'(?i:https?\s*://|ftp://|\bwww\.|\[/?url|\[link|<a\s)'
    # Domaine écrit sans « http » : extension en minuscules, pour ne pas prendre « ici.Ci-joint » pour un lien.
    # Les noms de technologies (asp.net, socket.io…) ne sont pas des liens : « .io » n'est pas retenu.
    r'|(?<![\w.-])(?!(?:asp|vb|ado)\.net(?![\w.-]))(?:[A-Za-z0-9-]+\.)+'
    r'(?:com|net|org|info|biz|ru|cn|xyz|top|click|shop|ly|tk|ci|fr)(?![\w-])')
INJECTION = re.compile(
    r'<\s*/?\s*(?:script|iframe|img|svg|object|embed|form|input|style|meta|link|body)\b|javascript\s*:'
    r'|\bon(?:error|load|click|mouseover|focus)\s*='
    r'|\bunion\s+(?:all\s+)?select\b|\bselect\s+(?:\*|[\w.]+(?:\s*,\s*[\w.]+)+)\s+from\s+\w|\binformation_schema\b'
    r'|\b(?:drop|truncate)\s+(?:table|database)\b|\binsert\s+into\s+\w+\s*(?:\(|values\b)|\bdelete\s+from\s+\w+\s*(?:where\b|;)'
    r'''|['"`]\s*\)?\s*\b(?:or|and)\s+['"]?\w+['"]?\s*=\s*['"]?\w|\bor\s+1\s*=\s*1\b|['"]\s*;\s*--'''
    r'|\b(?:pg_sleep|sleep|benchmark)\(\s*\d|\$\{jndi|\.\./\.\./|/etc/passwd|\{\{.*?\}\}|\{%',
    re.I | re.S)


def jeton(instant=None):
    """Jeton signé placé dans chaque formulaire : l'heure à laquelle il a été affiché."""
    return signing.dumps(time.time() if instant is None else instant, salt=SEL_JETON)


def age_du_jeton(valeur):
    """Secondes écoulées depuis l'affichage du formulaire, ou None si le jeton manque ou a été fabriqué."""
    try:
        return time.time() - float(signing.loads(valeur or '', salt=SEL_JETON))
    except (signing.BadSignature, TypeError, ValueError):
        return None


def examiner(donnees):
    """Cherche une injection puis un lien dans les champs envoyés. Renvoie (motif, nom du champ) ou None."""
    champs = [(nom, valeur[:LONGUEUR_EXAMINEE]) for nom, valeurs in donnees.lists() if nom not in CHAMPS_IGNORES
              for valeur in valeurs]
    for nom, valeur in champs:
        if INJECTION.search(valeur):
            return 'injection', nom
    for nom, valeur in champs:
        if LIEN.search(SITE_UCIV.sub(' ', ADRESSE_EMAIL.sub(' ', valeur))):
            return 'lien', nom
    return None


def _adresse_valide(ip):
    try:
        ipaddress.ip_address(ip)
        return True
    except ValueError:
        return False


def est_bloquee(ip):
    return _adresse_valide(ip) and AdresseBloquee.objects.filter(
        Q(expire_le__isnull=True) | Q(expire_le__gt=timezone.now()), ip=ip).exists()


def bloquer(request, motif, precision=''):
    """Bloque l'adresse de la requête et note l'événement dans le tableau Sécurité."""
    ip = adresse_client(request)
    if not _adresse_valide(ip):
        return
    AdresseBloquee.objects.update_or_create(
        ip=ip, defaults={'motif': motif, 'expire_le': timezone.now() + DUREE_BLOCAGE})
    libelle = dict(AdresseBloquee.MOTIFS)[motif]
    signaler(request, 'blocage', f'{libelle} ({precision})' if precision else libelle)


def _refus(request, page, statut):
    return render(request, 'app/layout/envoi_refuse.html',
                  {'page': page, 'seo': referencement.construire(request, None)}, status=statut)


def proteger(delai_minimal):
    """Décorateur de vue d'un formulaire public. `delai_minimal` : secondes qu'il faut au moins pour le remplir."""
    def decorateur(vue):
        @wraps(vue)
        def enveloppe(request, *args, **kwargs):
            utilisateur = getattr(request, 'user', None)
            if request.method != 'POST' or (utilisateur is not None and utilisateur.is_staff):
                return vue(request, *args, **kwargs)
            ip = adresse_client(request)
            if est_bloquee(ip):
                return _refus(request, content.PAGE_BLOQUEE, 403)

            motif, precision = None, ''
            if attente('rafale', ip, RAFALE, RAFALE_FENETRE):
                motif = 'rafale'
            elif request.POST.get('site_web'):
                signaler_piege(request)
                motif = 'piege'
            else:
                trouve = examiner(request.POST)
                if trouve:
                    motif, precision = trouve

            if not motif:
                age = age_du_jeton(request.POST.get('jeton_envoi'))
                if age is None:
                    # Page ouverte avant une mise à jour, ou jeton fabriqué : rien n'est enregistré, mais pas de blocage.
                    return _refus(request, content.PAGE_FORMULAIRE_EXPIRE, 400)
                if age < delai_minimal:
                    motif = 'rapide'

            if motif:
                bloquer(request, motif, precision)
                return _refus(request, content.PAGE_BLOQUEE, 403)
            return vue(request, *args, **kwargs)
        return enveloppe
    return decorateur
