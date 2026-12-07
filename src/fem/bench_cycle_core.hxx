#pragma once

#include <cstdint>

/* No PETSc dependency: the same composition is exercised by the independent
   noncommuting dense-matrix oracle. Operations return the original error code.
   Coarse includes its fixed weight. Counts represent completed actual actions,
   not Krylov iterations or inferred factor events. */
namespace bench_cycle {
enum class Kind { Ras, RasTwo, Additive, PreCoarse, PreCoarsePost };
struct Counts {
  std::uint64_t started, completed, pre, post, coarse, residualMatMult;
  std::uint64_t restriction, coarseSolve, prolongation;
};
inline const char *Name(Kind kind)
{
  switch (kind) {
  case Kind::Ras: return "ras";
  case Kind::RasTwo: return "ras2";
  case Kind::Additive: return "additive";
  case Kind::PreCoarse: return "pre-coarse";
  case Kind::PreCoarsePost: return "pre-coarse-post";
  }
  return "invalid";
}
inline bool LocalOnly(Kind kind) { return kind == Kind::Ras || kind == Kind::RasTwo; }
inline bool ResidualNeeded(Kind kind) { return kind != Kind::Ras && kind != Kind::Additive; }
inline bool PostNeeded(Kind kind) { return kind == Kind::RasTwo || kind == Kind::PreCoarsePost; }
inline bool Valid(Kind kind, const Counts &c)
{
  const auto calls = c.completed;
  return kind >= Kind::Ras && kind <= Kind::PreCoarsePost && c.started == calls && c.pre == calls &&
    c.post == (PostNeeded(kind) ? calls : 0) && c.coarse == (LocalOnly(kind) ? 0 : calls) &&
    c.residualMatMult == (kind == Kind::PreCoarsePost ? 2*calls : ResidualNeeded(kind) ? calls : 0) &&
    c.restriction == c.coarse && c.coarseSolve == c.coarse && c.prolongation == c.coarse;
}
inline Counts Difference(const Counts &a, const Counts &b)
{
  return {a.started-b.started,a.completed-b.completed,a.pre-b.pre,a.post-b.post,a.coarse-b.coarse,
          a.residualMatMult-b.residualMatMult,a.restriction-b.restriction,a.coarseSolve-b.coarseSolve,a.prolongation-b.prolongation};
}
template<class Ops, class Vector>
auto Apply(Kind kind, Ops &ops, Vector rhs, Vector update, Vector residual, Vector work, Counts &count)
  -> decltype(ops.Pre(rhs,update))
{
  using Error = decltype(ops.Pre(rhs,update));
  if (kind < Kind::Ras || kind > Kind::PreCoarsePost) return static_cast<Error>(63);
  ++count.started;
  Error error = ops.Pre(rhs, update); if (error) return error;
  ++count.pre;
  if (kind == Kind::Ras) { ++count.completed; return static_cast<Error>(0); }
  Vector coarseRhs = rhs;
  if (ResidualNeeded(kind)) {
    error = ops.FineImage(update,residual); if (error) return error;
    ++count.residualMatMult;
    error = ops.FormResidual(rhs,residual); if (error) return error;
    coarseRhs = residual;
  }
  if (kind == Kind::RasTwo) {
    error = ops.Post(coarseRhs,work); if (error) return error;
    ++count.post;
  } else {
    error = ops.Coarse(coarseRhs,work); if (error) return error;
    ++count.coarse;
  }
  error = ops.AddInto(update,work); if (error) return error;
  if (kind == Kind::PreCoarsePost) {
    error = ops.FineImage(update,residual); if (error) return error;
    ++count.residualMatMult;
    error = ops.FormResidual(rhs,residual); if (error) return error;
    error = ops.Post(residual,work); if (error) return error;
    ++count.post;
    error = ops.AddInto(update,work); if (error) return error;
  }
  ++count.completed;
  return static_cast<Error>(0);
}
} // namespace bench_cycle
