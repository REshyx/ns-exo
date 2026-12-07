#include "bench_cycle_core.hxx"
#include <array>
#include <iomanip>
#include <iostream>

using Vector=std::array<double,4>;
using Matrix=std::array<std::array<double,4>,4>;
struct Operations {
  Matrix J,B,D,C;
  bench_cycle::Counts *counts;
  int pre=0,post=0,coarse=0,matvec=0;
  bool poison=false;
  bool rasTwo=false;
  static int Multiply(const Matrix &a,Vector *x,Vector *y) {
    Vector result{};
    for (int i=0;i<4;++i) for (int j=0;j<4;++j) result[i]+=a[i][j]*(*x)[j];
    *y=result; return 0;
  }
  int Pre(Vector*x,Vector*y) {++pre; return Multiply(B,x,y);}
  int Post(Vector*x,Vector*y) {++post; return Multiply(rasTwo ? B : D,x,y);}
  int Coarse(Vector*x,Vector*y) {
    ++coarse; if(poison)return 17;
    ++counts->restriction; ++counts->coarseSolve; ++counts->prolongation;
    return Multiply(C,x,y);
  }
  int FineImage(Vector*x,Vector*y) {++matvec;return Multiply(J,x,y);}
  int FormResidual(Vector*x,Vector*y) {for(int i=0;i<4;++i)(*y)[i]=(*x)[i]-(*y)[i];return 0;}
  int AddInto(Vector*x,Vector*y) {for(int i=0;i<4;++i)(*x)[i]+=(*y)[i];return 0;}
};
int main()
{
  std::cout << std::setprecision(17);
  int batches;
  if (!(std::cin>>batches) || batches<1 || batches>16)return 2;
  for(int batch=0;batch<batches;++batch){
    Operations base{};
    for(auto matrix:{&base.J,&base.B,&base.D,&base.C})for(auto &row:*matrix)for(auto &x:row)if(!(std::cin>>x))return 3;
    int vectors;if(!(std::cin>>vectors)||vectors<1||vectors>32)return 4;
    for(int v=0;v<vectors;++v){
      Vector rhs{};for(auto &x:rhs)if(!(std::cin>>x))return 5;
      for(int mode=0;mode<5;++mode){
        auto ops=base;bench_cycle::Counts counts{};ops.counts=&counts;
        ops.poison=(mode<=1);ops.rasTwo=(mode==1);Vector y{},r{},work{};
        const int error=bench_cycle::Apply(static_cast<bench_cycle::Kind>(mode),ops,&rhs,&y,&r,&work,counts);
        if(error||!bench_cycle::Valid(static_cast<bench_cycle::Kind>(mode),counts))return 6;
        std::cout<<"["<<batch<<","<<v<<","<<mode;
        for(auto x:y)std::cout<<","<<x;
        for(auto n:{counts.started,counts.completed,counts.pre,counts.post,counts.coarse,counts.residualMatMult,counts.restriction,counts.coarseSolve,counts.prolongation})std::cout<<","<<n;
        std::cout<<","<<ops.pre<<","<<ops.post<<","<<ops.coarse<<","<<ops.matvec<<"]\n";
      }
    }
    Vector rhs{1,2,3,4},y{},r{},work{};bench_cycle::Counts counts{};auto ops=base;ops.counts=&counts;ops.poison=true;
    if(bench_cycle::Apply(bench_cycle::Kind::Additive,ops,&rhs,&y,&r,&work,counts)!=17||counts.completed||counts.coarse||counts.started!=1||counts.pre!=1)return 7;
    bench_cycle::Counts untouched{};ops.counts=&untouched;
    if(bench_cycle::Apply(static_cast<bench_cycle::Kind>(99),ops,&rhs,&y,&r,&work,untouched)!=63||untouched.started)return 8;
  }
  return 0;
}
