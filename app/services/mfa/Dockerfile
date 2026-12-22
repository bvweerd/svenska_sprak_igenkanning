# Montreal Forced Aligner 3.x with the Swedish model and dictionary (swedish_mfa, CC BY 4.0).
# MFA 3 uses a PostgreSQL server that refuses to run as root, hence a separate user.
FROM condaforge/miniforge3:26.9.4-2
COPY services/mfa/requirements.txt /tmp/
RUN conda create -y -p /env -c conda-forge montreal-forced-aligner=3.4.5 python=3.11 postgresql \
    && conda clean -afy \
    && /env/bin/pip install --no-cache-dir -r /tmp/requirements.txt
ENV PATH=/env/bin:$PATH \
    MFA_ROOT_DIR=/mfa
# The base image already has a user with uid 1000 (ubuntu): remove it first.
RUN (userdel -r "$(getent passwd 1000 | cut -d: -f1)" 2>/dev/null || true) \
    && useradd -m -u 1000 mfa && mkdir -p /mfa /app && chown mfa:mfa /mfa /app
USER mfa
# Fetch the models while building, so that everything works offline. Straight from the GitHub releases:
# 'mfa model download' uses the GitHub API, which allows only 60 anonymous requests per hour.
ARG MFA_MODELS=https://github.com/MontrealCorpusTools/mfa-models/releases/download
ADD --chown=mfa:mfa ${MFA_MODELS}/acoustic-swedish_mfa-v2.0.0a/swedish_mfa.zip /mfa/pretrained_models/acoustic/
ADD --chown=mfa:mfa ${MFA_MODELS}/dictionary-swedish_mfa-v2.0.0a/swedish_mfa.dict /mfa/pretrained_models/dictionary/
ADD --chown=mfa:mfa ${MFA_MODELS}/g2p-swedish_mfa-v2.0.0a/swedish_mfa.zip /mfa/pretrained_models/g2p/
# Words that the dictionary lacks, such as names in the texts.
COPY common/extra_pronunciation.dict /tmp/
RUN cat /tmp/extra_pronunciation.dict >> /mfa/pretrained_models/dictionary/swedish_mfa.dict \
    && mfa model inspect acoustic swedish_mfa > /dev/null && mfa server init
WORKDIR /app
# mfa_api.py: alignment per recording; make_dictionary.py: pronunciation of names, when the texts are updated.
COPY --chown=mfa:mfa services/mfa/variants.tsv services/mfa/mfa_api.py services/mfa/alignment.py common/shared.py ./
COPY --chown=mfa:mfa dictionary/make_dictionary.py ./
CMD ["python", "mfa_api.py"]
