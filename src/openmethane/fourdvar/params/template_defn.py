#
# Copyright 2016 University of Melbourne.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#

import os

from openmethane.fourdvar.env import env
from openmethane.fourdvar.params.root_path_defn import store_path

template_dir = env.path("TEMPLATE_DIR", os.path.join(store_path, "templates"))

# Made by scripts/cmaq_preprocess/make_template.py, whose docstring says what
# reads each. Only their structure is used.
conc = os.path.join(template_dir, "conc_template.nc")
force = os.path.join(template_dir, "force_template.nc")
sense_emis = os.path.join(template_dir, "sense_emis_template.nc")
sense_conc = os.path.join(template_dir, "sense_conc_template.nc")
sense_bcon = os.path.join(template_dir, "sense_bcon_template.nc")

# The emissions are records, not templates: their values are the prior
# emissions, which the forward run scales by the multipliers
emis = os.path.join(template_dir, "record", "emis_record_<YYYY-MM-DD>.nc")

# With EMIS_BASIS=domain_mean, the field the emission multipliers apply to,
# written by make_prior.py (see openmethane.fourdvar.emis_basis)
emis_basis = os.path.join(template_dir, "basis", "emis_basis_<YYYY-MM-DD>.nc")

# Path to the pre-calculated prior
prior_file = env.path("PRIOR_FILE")
