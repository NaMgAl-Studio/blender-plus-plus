/* SPDX-FileCopyrightText: 2026 Blender++ Contributors
 * SPDX-License-Identifier: GPL-2.0-or-later */
#include "hybrid_contribution.hh"
#include <iostream>
#include <limits>
#include <stdexcept>
#include <string>
using namespace blender::render::hybrid;
static void require(bool value) { if (!value) { throw std::runtime_error("assertion"); } }
static FilmContribution first()
{
  FilmContribution c;
  c.operation=1; c.epoch=9; c.generation=7; c.path_id=(uint64_t(1)<<63)+13;
  c.sample=42; c.backend=2; c.estimator=FilmEstimator::NativeBackground;
  c.world_uid=21; c.frame_time=23.999; c.ray_time=.25f;
  c.after={.5f,2.0f,4.0f,.25f};
  return c;
}
int main()
{
  int tests=0, failures=0;
  const auto test=[&](const char *name,auto fn) {
    tests++; try { fn(); std::cout<<"PASS "<<name<<'\n'; }
    catch (const std::exception &e) { failures++;std::cout<<"FAIL "<<name<<": "<<e.what()<<'\n'; }
  };
  test("empty_zero_Film_only",[] {FilmContributionLedger l;require(l.complete({}));require(!l.complete({0,0,1,0}));});
  test("raw_original_delta_and_uint64_identity",[] {FilmContributionLedger l;auto r=first();require(l.append(r));require(l.complete(r.after));require(l.records()[0].delta==std::array<double,4>{.5,2,4,.25});require(l.records()[0].path_id==r.path_id);});
  test("same_light_multiple_MIS_events_not_deduped",[] {FilmContributionLedger l;auto r=first();r.native_light_object=8;require(l.append(r));r.operation++;r.before=r.after;r.after={1,4,8,.25};require(l.append(r));require(l.records().size()==2);});
  test("EV_shaded_response_keeps_own_owner",[] {FilmContributionLedger l;auto r=first();r.backend=1;r.estimator=FilmEstimator::EeveeShadedResponse;require(l.append(r));});
  test("EV_cannot_claim_native_owner",[] {FilmContributionLedger l;auto r=first();r.backend=1;require(!l.append(r));require(l.records().empty());});
  test("native_cannot_claim_EV_owner",[] {FilmContributionLedger l;auto r=first();r.estimator=FilmEstimator::EeveeShadedResponse;require(!l.append(r));});
  test("repeated_operation_rejected_without_mutation",[] {FilmContributionLedger l;auto r=first();require(l.append(r));require(!l.append(r));require(l.records().size()==1&&l.complete(r.after));});
  test("skipped_write_rejected_without_resync",[] {FilmContributionLedger l;auto r=first();r.before={1,0,0,0};require(!l.append(r));require(l.complete({}));});
  test("missing_final_write_rejected",[] {FilmContributionLedger l;auto r=first();require(l.append(r));r.after[3]=.5;require(!l.complete(r.after));});
  test("negative_delta_and_HDR_not_clamped",[] {FilmContributionLedger l;auto r=first();r.after={100000,1,-4,.25};require(l.append(r));r.operation=2;r.before=r.after;r.after={2,-3,6,.5};require(l.append(r));require(l.records()[1].delta[0]==-99998&&l.records()[1].delta[1]==-4);});
  test("binary64_subtraction_preserves_binary32_tiny_delta",[] {FilmContributionLedger l;auto r=first();r.after[0]=1e-30f;require(l.append(r));require(l.records()[0].delta[0]==double(r.after[0]));});
  for (int field=0;field<5;field++) {
    test(("cross_identity_"+std::to_string(field)).c_str(),[=] {FilmContributionLedger l;auto r=first();require(l.append(r));r.operation=2;r.before=r.after;if(field==0)r.epoch++;if(field==1)r.generation++;if(field==2)r.path_id++;if(field==3)r.sample++;if(field==4)r.frame_time++;require(!l.append(r));});
  }
  for (int field=0;field<3;field++) {
    test(("missing_identity_"+std::to_string(field)).c_str(),[=] {FilmContributionLedger l;auto r=first();if(field==0)r.epoch=0;if(field==1)r.generation=0;if(field==2)r.path_id=0;require(!l.append(r));});
  }
  test("NaN_Inf_rejected",[] {FilmContributionLedger l;auto r=first();r.after[0]=std::numeric_limits<float>::quiet_NaN();require(!l.append(r));r=first();r.frame_time=std::numeric_limits<double>::infinity();require(!l.append(r));r.after[0]=std::numeric_limits<float>::infinity();require(!l.complete(r.after));});
  test("signed_zero_is_not_ignored",[] {FilmContributionLedger l;auto r=first();r.before[0]=-0.0f;require(!l.append(r));require(!l.complete({-0.0f,0,0,0}));});
  test("unknown_estimator_rejected",[] {FilmContributionLedger l;auto r=first();r.estimator=FilmEstimator(255);require(!l.append(r));});
  std::cout<<"TOTAL "<<tests<<" FAILED "<<failures<<" SCOPE Film_write_chain_ownership_only_not_native_world_or_P1\n";
  return failures ? 1 : 0;
}
